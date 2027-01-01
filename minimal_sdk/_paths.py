"""Config/data directory and server-target resolution.

Mirrors src/common/include/minimal/common/config_paths.hpp and
src/client/cli_args.cpp in the minimal repo, so the SDK finds the same server
and config the `minimal` binary does.
"""

from __future__ import annotations

import os
import warnings
from pathlib import Path

from .errors import MinimalError

UNIX_SCHEME = "unix://"
UNIX_PREFIX = "unix:"
# sockaddr_un.sun_path is 104 bytes on macOS (108 on Linux), NUL included.
# gRPC rejects longer paths as an invalid target, which surfaces only as a
# timeout, so refuse them up front with a message that says why.
MAX_SOCKET_PATH = 103


def _env_dir(var: str) -> Path | None:
    """An absolute directory from $var. A relative value is ignored with a
    warning, as the minimal binaries do (a spawned server chdirs to /, so it
    would resolve somewhere else entirely)."""
    value = os.environ.get(var)
    if not value:
        return None
    path = Path(value)
    if not path.is_absolute():
        warnings.warn(f"${var}={value!r} is relative; ignored, using the default location",
                      stacklevel=3)
        return None
    return path


def _home(what: str) -> Path:
    """$HOME, which must be set and absolute (HomeOrThrow): the passwd entry
    is not consulted, as the minimal binaries do not, and a relative value
    would resolve against this process's cwd here and against "/" in a
    spawned server. Asked only when no MINIMAL_* or XDG variable answers."""
    home = os.environ.get("HOME")
    if not home:
        raise MinimalError(f"cannot resolve the {what} directory: $HOME is unset")
    if not os.path.isabs(home):
        raise MinimalError(f"cannot resolve the {what} directory: $HOME is relative ({home!r})")
    return Path(home)


def config_dir() -> Path:
    """$MINIMAL_CONFIG_DIR, else $XDG_CONFIG_HOME/minimal, else ~/.config/minimal."""
    explicit = _env_dir("MINIMAL_CONFIG_DIR")
    if explicit is not None:
        return explicit
    xdg = _env_dir("XDG_CONFIG_HOME")
    if xdg is not None:
        return xdg / "minimal"
    return _home("config") / ".config" / "minimal"


def data_dir() -> Path:
    """$MINIMAL_DATA_DIR, else $XDG_DATA_HOME/minimal, else ~/.local/share/minimal."""
    explicit = _env_dir("MINIMAL_DATA_DIR")
    if explicit is not None:
        return explicit
    xdg = _env_dir("XDG_DATA_HOME")
    if xdg is not None:
        return xdg / "minimal"
    return _home("data") / ".local" / "share" / "minimal"


def default_socket_path() -> Path:
    return data_dir() / "server.sock"


def _unix(path: Path) -> str:
    text = str(path)
    if len(text.encode()) > MAX_SOCKET_PATH:
        raise ValueError(
            f"unix socket path is {len(text.encode())} bytes, over the "
            f"{MAX_SOCKET_PATH}-byte limit: {text}"
        )
    return UNIX_SCHEME + text


def _expand_tilde(path: str) -> str:
    """A leading "~" or "~/" becomes $HOME (ExpandTilde); "~user" is left as
    written, and so is everything when $HOME is unset or empty."""
    if not path.startswith("~") or (len(path) > 1 and path[1] != "/"):
        return path
    home = os.environ.get("HOME")
    return home + path[1:] if home else path


def resolve_target(server: str | os.PathLike[str] | None) -> str:
    """Turn a user-supplied server into a gRPC target.

    None -> the default unix socket. A unix socket URI ("unix://path" or
    gRPC's "unix:path") and a path (absolute, ./, ../, or *.sock, or any
    PathLike) become unix://<absolute path>: a spawned server runs in "/", so
    a relative path would name a different socket there. A leading "~" is
    expanded first, as `minimal --server` does. Any other string containing
    "://", or shaped host:port, is used as-is.
    """
    if server is None:
        return _unix(default_socket_path())
    if isinstance(server, os.PathLike):
        return _unix(Path(_expand_tilde(os.fspath(server))).resolve())
    text = str(server)
    if text.startswith(UNIX_SCHEME):
        return _unix(Path(os.path.abspath(text[len(UNIX_SCHEME):])))
    if text.startswith(UNIX_PREFIX):  # gRPC's "unix:path" form
        return _unix(Path(os.path.abspath(text[len(UNIX_PREFIX):])))
    if "://" in text:
        return text
    text = _expand_tilde(text)
    looks_like_path = (
        text.startswith(("/", "./", "../")) or text.endswith(".sock")
    )
    if looks_like_path:
        return _unix(Path(text).resolve())
    host, sep, port = text.rpartition(":")
    if sep and host and port.isdigit():
        return text
    raise ValueError(
        f"server {text!r} is neither a socket path nor host:port nor a URI"
    )


def socket_path_of(target: str) -> Path | None:
    """The filesystem path behind a unix:// target, else None."""
    if target.startswith(UNIX_SCHEME):
        return Path(target[len(UNIX_SCHEME):])
    return None
