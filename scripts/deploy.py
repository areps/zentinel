"""Copy the program to z/OS UNIX and tag the files. Uses your Zowe CLI profiles.

    python scripts/deploy.py /u/zentinel/app

Two kinds of file, because z/OS is an EBCDIC system:
  * Python and JSON are uploaded as they are (binary) and tagged UTF-8.
  * host/ (shell scripts, JCL, notes) is converted to EBCDIC (IBM-1047) and
    tagged so. The shell and JCL tools then work with any AUTOCVT setting. A
    shell script tagged UTF-8 fails with "missing closing quote" errors.
Nothing outside the target directory is touched.
"""

import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BINARY_PARTS = ("zentinel", "tests", "config")
APPROVED = "/u/zentinel"


def zowe(*arguments):
    # Call the CLI's JavaScript directly so Windows cmd.exe cannot re-parse quotes.
    main = os.path.join(os.environ.get("APPDATA", ""), "npm", "node_modules", "@zowe", "cli", "lib", "main.js")
    command = ["node", main] if os.path.exists(main) else ["zowe"]
    done = subprocess.run(command + list(arguments), capture_output=True, text=True, encoding="utf-8", errors="replace")
    sys.stdout.write(done.stdout)
    if done.returncode:
        sys.exit(f"zowe failed with return code {done.returncode}\n{done.stderr}")


def main():
    target = sys.argv[1].rstrip("/") if len(sys.argv) > 1 else f"{APPROVED}/app"
    if not (target == APPROVED or target.startswith(APPROVED + "/")) or ".." in target or not target.replace("/", "").replace("_", "").isalnum():
        sys.exit(f"refusing to deploy outside {APPROVED}: {target}")
    with tempfile.TemporaryDirectory() as staging:
        for part in BINARY_PARTS:
            ignore = shutil.ignore_patterns("__pycache__", "*.pyc", "zentinel.json", "*.token")
            shutil.copytree(os.path.join(ROOT, part), os.path.join(staging, part), ignore=ignore)
        zowe("zos-files", "upload", "dir-to-uss", staging, target, "--binary", "--recursive")
    zowe("zos-files", "upload", "dir-to-uss", os.path.join(ROOT, "host"), f"{target}/host")
    tags = " && ".join(f"chtag -R -t -c UTF-8 {target}/{part}" for part in BINARY_PARTS)
    finish = f"{tags} && chtag -R -t -c IBM-1047 {target}/host && chmod -R g+rX,go-w {target} && chmod a+x {target}/host/*.sh"
    zowe("zos-uss", "issue", "ssh", f"{finish} && echo deployed", "--exec")


if __name__ == "__main__":
    main()
