# -*- coding: utf-8 -*-
"""Portable path & secret loader for Alice: Madness Returns PS3 CHS workspace.

All project-internal paths resolve relative to REPO_ROOT.
External inputs (original ISO/PKG, PC patch source, PS3 signing tools, font TTFs,
and optional retail PKG decryption key) are read from environment variables or an
untracked `.env.local` file in REPO_ROOT.
"""
import os

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_env_local():
    env_path = os.path.join(REPO_ROOT, ".env.local")
    if not os.path.isfile(env_path):
        return
    with open(env_path, "r", encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k and k not in os.environ:
                os.environ[k] = v


_load_env_local()


def repo_path(*parts):
    return os.path.join(REPO_ROOT, *parts)


def get_env_path(name, default=""):
    return os.environ.get(name, default)


def get_ps3_pkg_key():
    hx = os.environ.get("PS3_PKG_KEY_HEX", "").strip()
    if len(hx) != 32:
        raise RuntimeError(
            "Missing PS3_PKG_KEY_HEX (32 hex chars). Configure it in .env.local or environment variables."
        )
    return bytes.fromhex(hx)
