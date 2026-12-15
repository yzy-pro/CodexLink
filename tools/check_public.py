"""Review the exact Git index before each public release. Report paths, not matches."""
import hashlib
import re
import subprocess
import sys
from pathlib import PurePosixPath

WRAPPER = "81a82aaea5abcc8ff68b3dfcb58b3c3c429378efd98e7433460610fecd7ae45f"
EXAMPLE = "00000000-0000-4000-8000-000000000000"
SENSITIVE = re.compile(
    r"(?i)(?:/(?:home|Users|opt)/[^\s/]+/|[a-z]:\\Users\\|"
    r"\b[\da-f]{8}-(?:[\da-f]{4}-){3}[\da-f]{12}\b|"
    r"[\w.+-]+@[\w.-]+\.[a-z]{2,}|"
    r"-{5}BEGIN [^\n]*PRIVATE KEY|(?:gh[pousr]_|github_pat_|sk-|AKIA)[\w-]{16,}|"
    r"Bearer [a-z0-9_.-]{16,}|https?://[^\s/]+:[^\s/]+@|"
    r"\b(?:10|192\.168|172\.(?:1[6-9]|2\d|3[01]))(?:\.\d{1,3}){2,3}\b)"
)
DENIED = re.compile(
    r"(?i)(?:^|/)(?:\.env[^/]*|\.localtest|\.idea|\.gradle|build|verification|"
    r"local\.properties|auth\.json|google-services\.json|.*\.(?:jks|keystore|pem|key|"
    r"p12|sqlite\w*|db|jsonl|log|token|apk|aab))(?:/|$)"
)


def git(*args):
    return subprocess.check_output(["git", *args])


def main():
    bad = []
    files = git("ls-files", "-z", "--stage").decode().split("\0")[:-1]
    for entry in files:
        attrs, path = entry.split("\t", 1)
        mode, obj, stage = attrs.split()
        data = git("cat-file", "blob", obj)
        if stage != "0" or mode not in ("100644", "100755") or DENIED.search(path):
            bad.append(path)
        elif PurePosixPath(path).as_posix() == "android/gradle/wrapper/gradle-wrapper.jar":
            if hashlib.sha256(data).hexdigest() != WRAPPER:
                bad.append(path)
        elif b"\0" in data or SENSITIVE.search(data.decode().replace(EXAMPLE, "")):
            bad.append(path)
    if bad:
        print("Review before publishing:", *bad, sep="\n", file=sys.stderr)
        return 1
    print(f"Index checked: {len(files)} files. Review diff manually as well.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
