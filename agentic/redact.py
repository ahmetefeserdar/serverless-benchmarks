"""Copy raw experiment outputs with cloud function addresses replaced.

SeBS makes HTTP-triggered functions publicly callable, and our team repository
is public, so files that contain function addresses must not be committed while
the functions exist. Raw outputs go to agentic/experiments/private/ (git-ignored);
this script writes redacted copies for experiments/data/.

The cloud project id is redacted too: with project id, region and function
name, a Cloud Functions address can be rebuilt. It is read from SeBS's local
cache (cache/gcp.json, git-ignored) or given with --also.

Usage:
  python3 agentic/redact.py <src_dir> <dst_dir> [--also TEXT ...]
"""
import os
import re
import shutil
import sys
import json

PATTERNS = [
    re.compile(r"https?://[A-Za-z0-9.-]+\.run\.app[^\s\"']*"),
    re.compile(r"https?://[A-Za-z0-9.-]+\.cloudfunctions\.net[^\s\"']*"),
    re.compile(r"https?://[A-Za-z0-9.-]+\.lambda-url\.[A-Za-z0-9.-]+\.on\.aws[^\s\"']*"),
]
TEXT = (".json", ".csv", ".log", ".txt", ".md")


def project_ids():
    try:
        cache = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "cache", "gcp.json")))
    except (OSError, ValueError):
        return []
    found = set()

    def walk(x):
        if isinstance(x, dict):
            for k, v in x.items():
                if k in ("project_id", "project_name") and isinstance(v, str) and v:
                    found.add(v)
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(cache)
    return sorted(found)


EXTRA = []


def redact(text):
    for p in PATTERNS:
        text = p.sub("<function-url>", text)
    for word in EXTRA:
        text = text.replace(word, "<project>")
    return text


def main():
    args = sys.argv[1:]
    also = [args[i + 1] for i, a in enumerate(args) if a == "--also"]
    src, dst = [a for i, a in enumerate(args) if a != "--also" and (i == 0 or args[i - 1] != "--also")][:2]
    EXTRA.extend(sorted(set(project_ids() + also), key=len, reverse=True))
    n = 0
    for root, _, files in os.walk(src):
        for f in files:
            s = os.path.join(root, f)
            d = os.path.join(dst, os.path.relpath(s, src))
            os.makedirs(os.path.dirname(d), exist_ok=True)
            if f.endswith(TEXT):
                with open(s, errors="replace") as fh:
                    text = fh.read()
                red = redact(text)
                n += red != text
                with open(d, "w") as fh:
                    fh.write(red)
            else:
                shutil.copy2(s, d)
    print(f"redacted copy in {dst} ({n} files had addresses)")


if __name__ == "__main__":
    main()
