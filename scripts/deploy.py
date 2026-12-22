"""Copy the program to the approved development directory on z/OS.

    python scripts/deploy.py ZENTDEV@host /u/zentinel/app [ssh options]

Deploy as the user who owns the directory. Anything after the directory is
passed to both ssh and sftp, so use only options that mean the same in both,
for example: -i ~/.ssh/zentinel_dev or -o Port=2222. Key logon is required.

Two kinds of file, because z/OS is an EBCDIC system:
  * Python and test data go up over sftp as they are and are tagged UTF-8.
  * config/ is plain ASCII and is tagged ISO8859-1, so that vi can edit a copy.
    vi shows a UTF-8 tagged file as garbage unless _BPXK_AUTOCVT=ALL is set.
  * host/ (shell scripts, REXX, JCL, notes) is converted to EBCDIC (IBM-1047)
    and tagged so. The shell and JCL tools then work with any AUTOCVT setting.
    A shell script tagged UTF-8 fails with "missing closing quote" errors.
Nothing outside the target directory is touched.
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APPROVED = "/u/zentinel"
BINARY_PARTS = ("zentinel", "tests", "config")
UPLOAD = ".upload"  # host/ lands here first, then is converted


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    login, target, options = sys.argv[1], sys.argv[2].rstrip("/"), sys.argv[3:]
    # Never the home directory itself: the chmod below would open up its secrets.
    if not re.fullmatch(APPROVED + r"(/\w+)+", target):
        sys.exit(f"refusing to deploy outside {APPROVED}: {target}")
    ssh = ["ssh", *options, login]

    with tempfile.TemporaryDirectory() as staging:
        ignore = shutil.ignore_patterns("__pycache__", "*.pyc", "zentinel.json", "*.token")
        for part in BINARY_PARTS:
            shutil.copytree(os.path.join(ROOT, part), os.path.join(staging, part), ignore=ignore)
        shutil.copytree(os.path.join(ROOT, "host"), os.path.join(staging, UPLOAD), ignore=ignore)

        parts = " ".join((*BINARY_PARTS, UPLOAD))
        subprocess.run([*ssh, f"mkdir -p {target}/host && cd {target} && rm -rf {UPLOAD} && mkdir -p {parts}"], check=True)
        batch = "".join(f"put -r {part} {target}/\n" for part in (*BINARY_PARTS, UPLOAD))
        subprocess.run(["sftp", "-q", "-b", "-", *options, login], input=batch.encode(), cwd=staging, check=True)

    steps = [f"cd {target}"]
    steps += [f"chtag -R -t -c {'ISO8859-1' if part == 'config' else 'UTF-8'} {part}" for part in BINARY_PARTS]
    steps += [
        f'for f in {UPLOAD}/*; do iconv -f ISO8859-1 -t IBM-1047 "$f" > "host/${{f##*/}}" || exit 8; done',
        f"rm -r {UPLOAD}",
        "chtag -R -t -c IBM-1047 host",
        "chmod -R g+rX,go-w .",
        "chmod a+x host/*.sh host/*.rexx",
        "echo deployed",
    ]
    subprocess.run([*ssh, " && ".join(steps)], check=True)


if __name__ == "__main__":
    main()
