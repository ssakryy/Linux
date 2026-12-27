import argparse
import difflib
import hashlib
import json
import logging
import shutil
import sys
from datetime import datetime
from pathlib import Path

import yaml

try:
    import requests
except ImportError:
    requests = None


ROOT = Path(__file__).resolve().parent


def load_config(path: Path) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_env(path: Path) -> dict:
    env = {}
    if not path.exists():
        return env
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip()
    return env


def setup_logging(log_file: Path) -> logging.Logger:
    log_file.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("config-agent")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()
    fmt = logging.Formatter("%(asctime)s | %(levelname)s | %(message)s")
    fh = logging.FileHandler(log_file, encoding="utf-8")
    fh.setFormatter(fmt)
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    logger.addHandler(fh)
    logger.addHandler(sh)
    return logger


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def collect_files(watch_dir: Path, patterns: list) -> list:
    files = []
    for pattern in patterns:
        for p in watch_dir.rglob(pattern):
            if p.is_file():
                files.append(p)
    return sorted(set(files))


def baseline_path(baseline_dir: Path) -> Path:
    return baseline_dir / "baseline.json"


def load_baseline(baseline_dir: Path) -> dict:
    p = baseline_path(baseline_dir)
    if not p.exists():
        return {}
    return json.loads(p.read_text(encoding="utf-8"))


def save_baseline(baseline_dir: Path, data: dict) -> None:
    baseline_dir.mkdir(parents=True, exist_ok=True)
    baseline_path(baseline_dir).write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def send_telegram(text: str, config: dict, env: dict, logger: logging.Logger) -> None:
    if not config.get("telegram", {}).get("enabled"):
        return
    if requests is None:
        logger.warning("requests не установлен, Telegram отключён")
        return
    token = env.get("TELEGRAM_BOT_TOKEN")
    chat_id = env.get("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        logger.warning("Telegram включён, но токен/chat_id не заданы")
        return
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    try:
        requests.post(url, json={"chat_id": chat_id, "text": text}, timeout=10)
    except Exception as e:
        logger.warning(f"Не удалось отправить Telegram: {e}")


def cmd_init(args, config, logger):
    watch_dir = Path(config["watch_dir"])
    baseline_dir = Path(config["baseline_dir"])
    baseline_dir.mkdir(parents=True, exist_ok=True)

    files = collect_files(watch_dir, config["patterns"])
    if not files:
        logger.error(f"В {watch_dir} не найдено файлов по маскам {config['patterns']}")
        sys.exit(1)

    baseline = load_baseline(baseline_dir)
    if baseline and not args.force:
        logger.warning(
            "Эталон уже существует. Перезапись запрещена (задание). "
            "Используйте --force только для учебного сброса."
        )
        return

    data = {}
    for f in files:
        rel = f.relative_to(watch_dir).as_posix()
        stored = baseline_dir / "files" / rel
        stored.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, stored)
        data[rel] = {
            "sha256": sha256(f),
            "saved_at": datetime.now().isoformat(timespec="seconds"),
        }
        logger.info(f"Эталон сохранён: {rel}")

    save_baseline(baseline_dir, data)
    logger.info(f"Готово. Файлов в эталоне: {len(data)}")


def cmd_check(args, config, env, logger):
    watch_dir = Path(config["watch_dir"])
    baseline_dir = Path(config["baseline_dir"])
    baseline = load_baseline(baseline_dir)
    if not baseline:
        logger.error("Эталон не найден. Сначала выполните: python agent.py init")
        sys.exit(1)

    current = {}
    for f in collect_files(watch_dir, config["patterns"]):
        rel = f.relative_to(watch_dir).as_posix()
        current[rel] = sha256(f)

    events = []

    for rel, meta in baseline.items():
        if rel not in current:
            events.append(("deleted", rel))
        elif current[rel] != meta["sha256"]:
            events.append(("modified", rel))

    for rel in current:
        if rel not in baseline:
            events.append(("new", rel))

    if not events:
        logger.info("Расхождений нет.")
        return

    for kind, rel in events:
        logger.info(f"[{kind.upper()}] {rel}")
        send_telegram(f"Изменение конфигурации: {kind} — {rel}", config, env, logger)

    logger.info(f"Всего расхождений: {len(events)}")


def cmd_diff(args, config, logger):
    watch_dir = Path(config["watch_dir"])
    baseline_dir = Path(config["baseline_dir"])
    rel = args.file
    stored = baseline_dir / "files" / rel
    current = watch_dir / rel

    if not stored.exists():
        logger.error(f"В эталоне нет файла: {rel}")
        sys.exit(1)
    if not current.exists():
        logger.error(f"Текущий файл отсутствует: {current}")
        sys.exit(1)

    a = stored.read_text(encoding="utf-8").splitlines(keepends=True)
    b = current.read_text(encoding="utf-8").splitlines(keepends=True)
    diff = difflib.unified_diff(a, b, fromfile=f"baseline/{rel}", tofile=f"current/{rel}")
    out = "".join(diff)
    print(out if out else "Различий нет.")
    logger.info(f"Показан diff для {rel}")


def cmd_restore(args, config, logger):
    watch_dir = Path(config["watch_dir"])
    baseline_dir = Path(config["baseline_dir"])
    rel = args.file
    stored = baseline_dir / "files" / rel
    current = watch_dir / rel

    if not stored.exists():
        logger.error(f"В эталоне нет файла: {rel}")
        sys.exit(1)

    if current.exists():
        a = stored.read_text(encoding="utf-8").splitlines(keepends=True)
        b = current.read_text(encoding="utf-8").splitlines(keepends=True)
        diff = difflib.unified_diff(a, b, fromfile=f"baseline/{rel}", tofile=f"current/{rel}")
        print("".join(diff) or "Различий нет.")
    else:
        print(f"Файл {rel} отсутствует в текущей папке — будет восстановлен из эталона.")

    answer = input(f"Восстановить {rel} из эталона? [y/N]: ").strip().lower()
    if answer != "y":
        print("Отменено.")
        return

    if current.exists():
        backup_dir = baseline_dir / "backups" / datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(current, backup_dir / Path(rel).name)
        logger.info(f"Текущая версия сохранена в {backup_dir}")

    current.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(stored, current)
    logger.info(f"Восстановлен файл: {rel}")


def main():
    parser = argparse.ArgumentParser(description="Агент контроля конфигураций")
    parser.add_argument("--config", default=str(ROOT / "config.yaml"))
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init", help="Сохранить эталон")
    p_init.add_argument("--force", action="store_true")

    sub.add_parser("check", help="Найти расхождения")

    p_diff = sub.add_parser("diff", help="Показать различия файла")
    p_diff.add_argument("file")

    p_restore = sub.add_parser("restore", help="Восстановить файл из эталона")
    p_restore.add_argument("file")

    args = parser.parse_args()

    config = load_config(Path(args.config))
    env = load_env(ROOT / ".env")
    logger = setup_logging(Path(config["log_file"]))

    if args.cmd == "init":
        cmd_init(args, config, logger)
    elif args.cmd == "check":
        cmd_check(args, config, env, logger)
    elif args.cmd == "diff":
        cmd_diff(args, config, logger)
    elif args.cmd == "restore":
        cmd_restore(args, config, logger)


if __name__ == "__main__":
    main()