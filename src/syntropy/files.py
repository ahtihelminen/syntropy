"""The project's files, and the `@` word in the prompt that names one."""

import re
import subprocess
from pathlib import Path


def partial_path(text_before, text_after):
    """What follows the `@` of the word that ends at the cursor, or None without such a word."""
    word = re.search(r"(?<!\S)@(\S*)$", text_before)
    return word[1] if word and not text_after[:1].strip() else None


def project_files(folder):
    """The files under `folder` that git does not ignore. None outside a repository."""
    listing = ["git", "-C", folder, "ls-files", "-z", "--cached", "--others", "--exclude-standard"]
    result = subprocess.run(listing, capture_output=True, text=True)
    return sorted(path for path in set(result.stdout.split("\0")) if Path(folder, path).is_file())
