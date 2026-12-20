"""Model choices and Windows user-scoped credentials for the desktop assistant."""
import base64
from contextlib import closing
import ctypes as ct
from ctypes import wintypes
import http.client
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import monotonic
import tomllib
from urllib.parse import urlsplit
from uuid import uuid4


MODELS = Path(os.environ.get("CLASH_ENV_AGENT", r"D:\VPN\network-agent")) / "config" / "models.toml"
PREFERENCES = Path(os.environ["LOCALAPPDATA"]) / "ClashEnvironment" / "desktop-models.json"
NEW_AGGREGATE = "aggregate/new"
_local_cache = (0.0, ())


class Blob(ct.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ct.c_void_p)]


def dpapi(data, encrypt):
    source = ct.create_string_buffer(data)
    input_blob, output = Blob(len(data), ct.addressof(source)), Blob()
    crypt = ct.windll.crypt32.CryptProtectData if encrypt else ct.windll.crypt32.CryptUnprotectData
    if not crypt(ct.byref(input_blob), None, None, None, None, 1, ct.byref(output)):
        raise ct.WinError()
    try:
        return ct.string_at(output.data, output.size)
    finally:
        ct.windll.kernel32.LocalFree(ct.c_void_p(output.data))


def _preferences():
    try:
        return json.loads(PREFERENCES.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def _ollama_models():
    global _local_cache
    now = monotonic()
    if now < _local_cache[0]:
        return _local_cache[1]
    models = []
    try:
        with closing(http.client.HTTPConnection("127.0.0.1", 11434, timeout=0.6)) as conn:
            conn.request("GET", "/api/tags")
            response = conn.getresponse()
            if response.status == 200:
                for item in json.loads(response.read(1024 * 1024)).get("models", []):
                    name = item.get("name", "")
                    if name and not item.get("remote_host") and not item.get("remote_model") and "embed" not in name.lower():
                        models.append(name)
    except (OSError, ValueError, http.client.HTTPException):
        pass
    _local_cache = (now + 4, tuple(models))
    return _local_cache[1]


def _aggregate_base(address):
    try:
        url = urlsplit(address)
        if (url.scheme == "https" and url.hostname and url.port != 0 and
                not (url.username is not None or url.query or url.fragment) and
                address.isascii() and not any(char.isspace() or ord(char) < 32 for char in address) and
                not any(char in address for char in "\\?#")):
            path = url.path.rstrip("/").removesuffix("/chat/completions")
            return f"https://{url.netloc.lower()}{path}"
    except (TypeError, ValueError):
        pass
    raise ValueError("请输入 HTTPS API 地址。可填写 Base URL 或完整的 /chat/completions 地址。")


def _saved_key(preferences, base, fallback=""):
    saved = preferences.get("keys", {}).get(base)
    try:
        return dpapi(base64.b64decode(saved), False).decode() if saved else fallback
    except (OSError, ValueError):
        return fallback


def configured_models(include_hidden=False):
    raw = tomllib.loads(MODELS.read_text(encoding="utf-8"))
    preferences = _preferences()
    choices = {}
    local_models = _ollama_models()
    for name, model in raw.get("models", {}).items():
        provider_id = model.get("provider", "")
        provider = raw.get("providers", {}).get(provider_id, {})
        base = model.get("base_url", provider.get("base_url", "")).rstrip("/")
        url = urlsplit(base)
        if url.username or url.password or url.query or url.fragment:
            continue
        local = url.scheme == "http" and url.hostname == "127.0.0.1" and url.port == 11434
        if not local and (url.scheme != "https" or not url.hostname):
            continue
        key = os.environ.get(model.get("key_env", provider.get("key_env", "")), "")
        if not local:
            key = _saved_key(preferences, base, key)
        model_id = model.get("model", name)
        if not local:
            model_id = preferences.get("ids", {}).get(name, model_id)
        choices[name] = {
            "key": key, "local": local, "ready": model_id in local_models if local else bool(key),
            "endpoint": "http://127.0.0.1:11434/api/chat" if local else base + "/chat/completions",
            "model": model_id, "base": base,
        }
    for name, aggregate in preferences.get("aggregates", {}).items():
        base = _aggregate_base(aggregate["base"])
        key = _saved_key(preferences, base)
        choices[name] = {
            "key": key, "local": False, "ready": bool(key),
            "endpoint": base + "/chat/completions",
            "model": aggregate["model"], "base": base, "aggregate": True,
        }
    already_listed = {model["model"] for model in choices.values() if model["local"]}
    for name in local_models:
        if name not in already_listed:
            choices["ollama/" + name] = {
                "key": "", "local": True, "ready": True,
                "endpoint": "http://127.0.0.1:11434/api/chat", "model": name, "base": "",
            }
    hidden = set(preferences.get("hidden", []))
    visible = {name: entry for name, entry in choices.items() if name not in hidden}
    default = next((name for name in (preferences.get("default"), raw.get("default"))
                    if name in visible), None)
    return choices if include_hidden else visible, default


def model_options():
    models, default = configured_models(include_hidden=True)
    hidden = set(_preferences().get("hidden", []))
    options = {
        name: {key: entry[key] for key in ("local", "ready", "model", "base", "aggregate") if key in entry}
        | {"hidden": name in hidden}
        for name, entry in models.items()
    }
    return options, default


def _write_preferences(settings):
    PREFERENCES.parent.mkdir(exist_ok=True, parents=True)
    with NamedTemporaryFile(dir=PREFERENCES.parent, delete=False) as output:
        pending = Path(output.name)
        output.write(json.dumps(settings, ensure_ascii=False).encode())
    try:
        os.replace(pending, PREFERENCES)
    finally:
        pending.unlink(missing_ok=True)


def change_model_visibility(name, remove):
    models, _ = configured_models(include_hidden=True)
    model = models.get(name)
    if model is None:
        raise ValueError("该模型当前不可用。")
    settings = _preferences()
    hidden = set(settings.get("hidden", []))
    if remove and model.get("aggregate"):
        del settings["aggregates"][name]
        base = model["base"]
        if not any(entry["base"] == base for other, entry in models.items() if other != name):
            settings.get("keys", {}).pop(base, None)
    elif remove:
        hidden.add(name)
    else:
        hidden.discard(name)
    settings["hidden"] = sorted(hidden)
    if remove and settings.get("default") == name:
        del settings["default"]
    _write_preferences(settings)


def save_model(name, model_id=None, key="", make_default=False, clear_key=False, base_url=""):
    models, _ = configured_models()
    model = models.get(name)
    if not model and name != NEW_AGGREGATE:
        raise ValueError("请选择一个模型。")
    settings = _preferences()
    aggregate = name == NEW_AGGREGATE or model.get("aggregate")
    if aggregate or not model["local"]:
        if not model_id or len(model_id) > 160 or any(ord(char) < 33 for char in model_id):
            raise ValueError("请输入服务商提供的模型 ID。")
        base = model["base"] if not aggregate else _aggregate_base(base_url)
        if aggregate:
            entries = settings.setdefault("aggregates", {})
            existing = next((item for item, value in entries.items()
                             if value == {"base": base, "model": model_id}), None)
            if name == NEW_AGGREGATE:
                name = existing or "aggregate/" + uuid4().hex
            elif existing and existing != name:
                raise ValueError("这个 API 地址下已配置该模型。")
            if clear_key and (not model or model["base"] != base):
                raise ValueError("请分开保存地址和移除 Key。")
            if not key and not clear_key and not _saved_key(settings, base):
                raise ValueError("请填写该 API 地址的 Key。")
            entries[name] = {"base": base, "model": model_id}
        else:
            settings.setdefault("ids", {})[name] = model_id
        keys = settings.setdefault("keys", {})
        if clear_key:
            keys.pop(base, None)
        elif key:
            if len(key) > 1024 or not key.isascii() or any(ord(char) <= 32 or ord(char) >= 127 for char in key):
                raise ValueError("API Key 格式有误。")
            keys[base] = base64.b64encode(dpapi(key.encode(), True)).decode()
    if make_default:
        settings["default"] = name
    _write_preferences(settings)
    return name
