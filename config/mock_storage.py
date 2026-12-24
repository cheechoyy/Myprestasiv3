import stat

from django.core.exceptions import ImproperlyConfigured


def check_tree(path):
    """Reject redirects, including Windows junctions and SQLite sidecar links."""
    info = path.lstat()
    if (stat.S_ISLNK(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or path.resolve(strict=True) != path):
        raise ImproperlyConfigured("Redirected mock storage is not allowed.")
    if stat.S_ISDIR(info.st_mode):
        for child in path.iterdir():
            check_tree(child)
    elif not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ImproperlyConfigured("Mock storage requires ordinary, unshared files.")
