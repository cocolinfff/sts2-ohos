#!/usr/bin/env python3
"""Sign the HAP with the key material the SDK already ships.

sdk/ohos/23/toolchains/lib carries OpenHarmony.p12 (all eight community aliases,
password 123456), the profile certificate chains and the unsigned profile
templates. That is enough to produce an installable HAP without DevEco Studio.

Two things in the profile are load-bearing and neither is optional:

  acls.allowed-acls must name ohos.permission.kernel.ALLOW_WRITABLE_CODE_MEMORY.
  The permission is system_basic (see PermissionDefinitions.json) while the app
  is normal APL, so declaring it in module.json5 alone gets the install refused.
  Without it HotSpot's JIT cannot get RWX pages and the bootstrap falls back to
  -Xint, which is roughly an order of magnitude slower.

  debug-info.device-ids is a UDID whitelist. A debug profile only installs on the
  devices listed in it, so it has to be regenerated per device -- hence the hdc
  query below. `hdc shell bm get --udid` is the only way to read it.

This signs with the OpenHarmony community root. A commercial HarmonyOS device
trusts Huawei's root instead and will reject it; for that, pass --profile with a
.p7b issued by AppGallery Connect (its acls must carry the same permission) plus
the matching --keystore/--app-cert/--app-alias.
"""

import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _env  # noqa: E402

TOOLCHAINS_ROOT = _env.OHOS_SDK / "toolchains"
TOOLCHAINS = TOOLCHAINS_ROOT
LIB = TOOLCHAINS / "lib"
JAVA = _env.HOST_JDK / "java"
KEYTOOL = _env.HOST_JDK / "keytool"

# hdc path / device discovery / UDID live in ONE place now (scripts/device.py).
# `python -I` needs the script dir added explicitly for the import to resolve.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import device as dev  # noqa: E402

DEFAULT_HAP = ROOT / "poc" / "host" / "entry" / "build" / "default" / "outputs" / "default" / "entry-default-unsigned.hap"
ACL = "ohos.permission.kernel.ALLOW_WRITABLE_CODE_MEMORY"


def fail(msg: str) -> None:
    print(f" !! {msg}", file=sys.stderr)
    sys.exit(1)


def run(argv: list[str], quiet: bool = False) -> str:
    printable = " ".join(str(a) for a in argv)
    if not quiet:
        print(f"  $ {printable}")
    p = subprocess.run([str(a) for a in argv], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    out = (p.stdout or "") + (p.stderr or "")
    if p.returncode != 0:
        print(out)
        fail(f"exit {p.returncode}: {printable}")
    return out


def read_json5_field(path: Path, key: str) -> str:
    """These two files carry comments, so a JSON parser will not take them.
    Only ever used for a single scalar, never for structure."""
    m = re.search(rf'"{key}"\s*:\s*"?([^",\n]+)"?', path.read_text(encoding="utf-8"))
    if not m:
        fail(f"{key} not found in {path}")
    return m.group(1).strip()


def device_udid(connect: str | None = None) -> str:
    """UDID via the shared device module (supports wireless tconn)."""
    try:
        key = dev.ensure_device(connect)
        return dev.device_udid(key)
    except RuntimeError as e:
        fail(str(e))


def export_cert(work: Path, keystore: Path, pwd: str, alias: str, name: str) -> str:
    out = work / name
    run([KEYTOOL, "-exportcert", "-rfc", "-alias", alias,
         "-keystore", keystore, "-storepass", pwd,
         "-storetype", "PKCS12", "-file", out], quiet=True)
    return out.read_text(encoding="utf-8")


def build_app_cert_chain(work: Path, keystore: Path, pwd: str) -> Path:
    """sign-app wants a chain, not a leaf, and wants it root-first -- the same
    order OpenHarmonyProfileRelease.pem uses.

    The leaf cannot come from the keystore: the cert stored under the application
    release alias there is self-signed. The CA-signed one the device trusts is the
    development-certificate embedded in the profile template, and it is the same
    key pair. Taking the keystore's copy fails with 11013004.
    """
    template = json.loads((LIB / "UnsgnedDebugProfileTemplate.json").read_text(encoding="utf-8"))
    parts = [
        export_cert(work, keystore, pwd, "openharmony application root ca", "root-ca.pem"),
        export_cert(work, keystore, pwd, "openharmony application ca", "app-ca.pem"),
        template["bundle-info"]["development-certificate"],
    ]
    out = work / "app-cert.pem"
    out.write_text("".join(p if p.endswith("\n") else p + "\n" for p in parts), encoding="utf-8")
    return out


def build_profile(work: Path, bundle: str, udid: str, leaf_pem: str) -> Path:
    template = json.loads((LIB / "UnsgnedDebugProfileTemplate.json").read_text(encoding="utf-8"))

    template["bundle-info"]["bundle-name"] = bundle
    # Must be the very certificate sign-app will use, or the device rejects the
    # HAP with a cert/profile mismatch rather than anything more specific.
    template["bundle-info"]["development-certificate"] = leaf_pem
    template["acls"]["allowed-acls"] = [ACL]
    template["permissions"]["restricted-permissions"] = []
    template["debug-info"]["device-ids"] = [udid]
    template["debug-info"]["device-id-type"] = "udid"

    now = int(time.time())
    template["validity"] = {"not-before": now - 86400, "not-after": now + 10 * 365 * 86400}

    out = work / "unsigned-profile.json"
    out.write_text(json.dumps(template, indent=2, ensure_ascii=False), encoding="utf-8")
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--hap", type=Path, default=DEFAULT_HAP)
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--udid", default=None, help="skip the hdc query")
    ap.add_argument("--connect", metavar="IP:PORT",
                    help="wireless: hdc tconn this endpoint before reading the UDID "
                         "(default from sts2.lock.json / HSTS1_HDC_ENDPOINT)")
    ap.add_argument("--profile", type=Path, default=None,
                    help="use an already-signed .p7b instead of generating one")
    ap.add_argument("--keystore", type=Path, default=LIB / "OpenHarmony.p12")
    ap.add_argument("--keystore-pwd", default="123456")
    ap.add_argument("--app-alias", default="openharmony application release")
    ap.add_argument("--app-cert", type=Path, default=None,
                    help="PEM; default is exported from the keystore alias")
    ap.add_argument("--profile-alias", default="openharmony application profile release")
    ap.add_argument("--profile-cert", type=Path, default=LIB / "OpenHarmonyProfileRelease.pem")
    ap.add_argument("--no-code-sign", action="store_true",
                    help="pass -signCode 0; the payload .so files are zips, not ELF")
    ap.add_argument("--workdir", type=Path, default=_env.BUILD / "signing")
    args = ap.parse_args()

    hap = args.hap
    if not hap.exists():
        fail(f"{hap} not built -- run scripts/build_hap.py first")
    out = args.out or hap.with_name(hap.name.replace("-unsigned", "-signed"))
    work = args.workdir
    work.mkdir(parents=True, exist_ok=True)

    bundle = read_json5_field(ROOT / "poc" / "host" / "AppScope" / "app.json5", "bundleName")
    compat = read_json5_field(ROOT / "poc" / "host" / "build-profile.json5", "compatibleSdkVersion")
    print(f"  bundle {bundle}, compatibleSdkVersion {compat}")

    if args.app_cert:
        app_cert = args.app_cert
    else:
        app_cert = build_app_cert_chain(work, args.keystore, args.keystore_pwd)
    chain = app_cert.read_text(encoding="utf-8")
    blocks = re.findall(r"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----", chain, re.S)
    if not blocks:
        fail(f"{app_cert} holds no certificate")
    leaf = blocks[-1] + "\n"

    if args.profile:
        profile = args.profile
        print(f"  profile               supplied: {profile.name}")
    else:
        udid = args.udid or device_udid(args.connect)
        print(f"  device UDID           {udid}")
        unsigned = build_profile(work, bundle, udid.upper(), leaf)
        profile = work / "signed-profile.p7b"
        run([JAVA, "-jar", LIB / "hap-sign-tool.jar", "sign-profile",
             "-mode", "localSign",
             "-keyAlias", args.profile_alias,
             "-keyPwd", args.keystore_pwd,
             "-signAlg", "SHA256withECDSA",
             "-keystoreFile", args.keystore,
             "-keystorePwd", args.keystore_pwd,
             "-profileCertFile", args.profile_cert,
             "-inFile", unsigned,
             "-outFile", profile])
        print(f"  profile               {profile.name} (acl: {ACL})")

    argv = [JAVA, "-jar", LIB / "hap-sign-tool.jar", "sign-app",
            "-mode", "localSign",
            "-keyAlias", args.app_alias,
            "-keyPwd", args.keystore_pwd,
            "-signAlg", "SHA256withECDSA",
            "-keystoreFile", args.keystore,
            "-keystorePwd", args.keystore_pwd,
            "-appCertFile", app_cert,
            "-profileFile", profile,
            "-profileSigned", "1",
            "-inFile", hap,
            "-inForm", "zip",
            "-compatibleVersion", compat,
            "-outFile", out]
    if args.no_code_sign:
        argv += ["-signCode", "0"]
    run(argv)

    if not out.exists():
        fail(f"sign-app reported success but {out} is not there")

    # verify-app re-reads the signature block out of the finished HAP, so it
    # catches a truncated write and a cert/profile mismatch that sign-app itself
    # would not notice. Absolute paths: the tool rejects relative ones.
    run([JAVA, "-jar", LIB / "hap-sign-tool.jar", "verify-app",
         "-inFile", out.resolve(), "-inForm", "zip",
         "-outCertChain", (work / "verify-chain.cer").resolve(),
         "-outProfile", (work / "verify-profile.p7b").resolve()], quiet=True)
    run([JAVA, "-jar", LIB / "hap-sign-tool.jar", "verify-profile",
         "-inFile", (work / "verify-profile.p7b").resolve(),
         "-outFile", (work / "verify-profile.json").resolve()], quiet=True)
    result = json.loads((work / "verify-profile.json").read_text(encoding="utf-8"))
    content = result["content"]
    if isinstance(content, str):
        content = json.loads(content)
    acls = content["acls"]["allowed-acls"]
    if ACL not in acls:
        fail(f"the signed profile does not grant {ACL} -- the JIT would fall back to -Xint")
    print(f"  verified              signature ok, acl ok, bundle {content['bundle-info']['bundle-name']}")

    print(f"\n  {out}\n  {out.stat().st_size / 1e6:.1f} MB")
    print(f"  install: py -3 scripts/run_device.py install")


if __name__ == "__main__":
    main()