"""Ban 目录与用户方案。与原有 config.json 分开，避免覆盖旧配置。"""
from dataclasses import dataclass, field
import hashlib
import json
from pathlib import Path

from src.config import CONFIG_PATH
from src.ban_official import BEFORE, EXISTING, check_icon

ASSET_DIR = Path(__file__).resolve().parent / "assets" / "ban"
RANKS = {"上忍": 2, "暗部": 3, "影级": 4, "超影": 5}


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


@dataclass
class Ninja:
    id: str
    character: str
    form: str
    rarity: str
    portrait: str
    base_order: int
    aliases: list[str] = field(default_factory=list)
    name_confirmed: bool = False
    sources: list[dict] = field(default_factory=list)
    reference: dict = field(default_factory=dict)

    @property
    def label(self):
        return f"{self.character or '待识别忍者'} · {self.form} [{self.id}]"

    def matches(self, query):
        text = " ".join([self.id, self.character, self.form, *self.aliases]).casefold()
        return all(word in text for word in query.casefold().split())


class Catalog:
    def __init__(self, asset_dir=ASSET_DIR, data_dir=None):
        self.asset_dir = Path(asset_dir)
        self.data_dir = Path(data_dir or CONFIG_PATH.parent / "ban_data")
        raw = (self.asset_dir / "catalog.json").read_bytes()
        self.digest = hashlib.sha256(raw).hexdigest()
        self.metadata = json.loads(raw)
        self.entries = [Ninja(**item) for item in self.metadata["entries"]]
        self.official_only = True
        self.by_id = {item.id: item for item in self.entries}
        if len(self.by_id) != len(self.entries):
            raise ValueError("忍者目录包含重复编号")
        self.overrides = {}
        self.load_error = ""
        self.official = []
        self.sync_error = ""
        self.index_path = self.data_dir / "official.json"
        if self.index_path.exists():
            try:
                items = json.loads(self.index_path.read_text(encoding="utf-8"))
                self._validate_official(items)
                self._append_official(items)
            except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
                self.sync_error = f"官网缓存读取失败，已保留内置目录。{exc}"
        path = self.data_dir / "names.json"
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if not isinstance(data, dict):
                    raise ValueError("名称文件格式不正确")
                for identifier, values in data.items():
                    if identifier not in self.by_id:
                        continue
                    self._validate_name(values)
                    self.overrides[identifier] = values
                    for key, value in values.items():
                        setattr(self.by_id[identifier], key, value)
            except (OSError, ValueError, TypeError) as exc:
                self.load_error = f"名称修订读取失败：{exc}"

        self.refresh_icons()

    def official_icon(self, ninja):
        return self.data_dir / "official" / (ninja.reference["official_id"] + ".png")

    def refresh_icons(self):
        self.available = set()
        for key in self.official_ids():
            try:
                check_icon((self.data_dir/"official"/(key+".png")).read_bytes())
                self.available.add(key)
            except (OSError, ValueError, TypeError):
                continue
        self.complete = self.official_ids() <= self.available

    def official_ids(self):
        return {n.reference.get("official_id") for n in self.entries}

    def _validate_official(self, items):
        seen = set()
        for item in items:
            key = item["key"]
            if not key.isascii() or not key.isdigit() or key in seen or item["rarity"] not in ("S", "A"):
                raise ValueError("官网目录编号或等级异常")
            seen.add(key)
            self._validate_name(dict(character=item["character"], form=item["form"],
                                     aliases=item["aliases"], name_confirmed=True))
            check_icon((self.data_dir / "official" / (key + ".png")).read_bytes())

    def _append_official(self, items):
        for item in items:
            key, rank = item["key"], item["rarity"]
            if key in self.official_ids():
                continue
            if key in EXISTING:
                ninja = self.by_id[EXISTING[key]]
            else:
                portrait = self.data_dir / "official" / (key + ".png")
                anchor = BEFORE.get(key)
                pos = (self.entries.index(self.by_id[anchor]) if anchor else
                       max(i for i,n in enumerate(self.entries) if n.rarity == rank) + 1)
                ninja = Ninja(f"{rank}-QQ{key}", "", "", rank, str(portrait.resolve()), pos)
                self.entries.insert(pos, ninja)
                self.by_id[ninja.id] = ninja
            if ninja.id not in self.overrides:
                ninja.character, ninja.form = item["character"], item["form"]
                ninja.aliases, ninja.name_confirmed = item["aliases"], True
            verified = key in BEFORE or key in EXISTING
            ninja.reference = dict(official_id=key, icon_url=item.get("url"),
                                   review="已核对游戏头像" if verified else "官网头像，尚未在游戏画面中验证")
            self.official.append(item)
        for i, ninja in enumerate(self.entries):
            ninja.base_order = i

    def install_official(self, downloads):
        if self.sync_error:
            raise ValueError(self.sync_error)
        added = []
        folder = self.data_dir / "official"
        folder.mkdir(parents=True, exist_ok=True)
        for item, raw in downloads:
            key = item["key"]
            if key in self.official_ids():
                continue
            if not key.isascii() or not key.isdigit():
                raise ValueError("官网编号异常")
            check_icon(raw)
            temp = folder / (key + ".tmp")
            temp.write_bytes(raw)
            temp.replace(folder / (key + ".png"))
            added.append(item)
        if added:
            self._validate_official(added)
            atomic_json(self.index_path, self.official + added)
            self._append_official(added)
        self.refresh_icons()
        return added

    @staticmethod
    def _validate_name(values):
        if not isinstance(values, dict) or set(values) != {"character", "form", "aliases", "name_confirmed"}:
            raise ValueError("名称修订字段不正确")
        if not all(isinstance(values[key], str) and values[key].strip() for key in ("character", "form")):
            raise ValueError("请填写角色名和具体形态（普通版本可填 普通）")
        if not isinstance(values["aliases"], list) or not all(isinstance(v, str) for v in values["aliases"]):
            raise ValueError("别名格式不正确")
        if not isinstance(values["name_confirmed"], bool):
            raise ValueError("名称核对状态不正确")

    def rename(self, identifier, character, form, aliases, confirmed):
        values = dict(character=character.strip(), form=form.strip(), aliases=aliases, name_confirmed=confirmed)
        self._validate_name(values)
        if confirmed and ("待核对" in form or "待识别" in character):
            raise ValueError("请先填写准确的角色名与形态，再标记已核对")
        updated = {**self.overrides, identifier: values}
        atomic_json(self.data_dir / "names.json", updated)
        self.overrides = updated
        for key, value in values.items():
            setattr(self.by_id[identifier], key, value)


@dataclass
class BanPlan:
    targets: list[str] = field(default_factory=list)

    def validate(self, catalog, require_names=True):
        if not 2 <= len(self.targets) <= 5:
            return "请按优先级预选 2 至 5 名忍者；选满 5 名可适应所有 Ban 名额"
        if len(set(self.targets)) != len(self.targets):
            return "预选名单不能重复"
        if any(identifier not in catalog.by_id for identifier in self.targets):
            return "名单包含已失效的忍者编号"
        if require_names and set(self.targets) & {"A-103", "A-105"}:
            return "飞段有两个形态共用头像，暂时无法自动区分"
        if require_names and any(not catalog.by_id[identifier].name_confirmed for identifier in self.targets):
            return "预选头像仍有名称或形态待核对，请先双击头像核对"
        return ""

    def save(self, directory):
        atomic_json(Path(directory) / "plan.json", {"version": 2, "targets": self.targets})

    @classmethod
    def load(cls, directory):
        path = Path(directory) / "plan.json"
        if not path.exists():
            return cls(), ""
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(raw["targets"], list) or not all(isinstance(x, str) for x in raw["targets"]):
                raise ValueError("优先级名单格式不正确")
            # 旧方案的 rank 不再参与决策，原有忍者及顺序完整保留。
            return cls(list(raw["targets"])), ""
        except (OSError, ValueError, KeyError, TypeError) as exc:
            return cls(), f"方案读取失败，原文件未修改：{exc}"


def effective_order(base_ids, pinned):
    """未知 B/C 忍者使用独立占位 ID，仍占一个位置。"""
    if len(pinned) != len(set(pinned)):
        raise ValueError("置顶名单不能重复")
    return list(pinned) + [identifier for identifier in base_ids if identifier not in pinned]


def row_column(order, identifier):
    index = order.index(identifier)
    return index // 8 + 1, index % 8 + 1
