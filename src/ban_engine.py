"""只处理观测与决策，不直接控制鼠标；回放和实时使用同一个控制器。"""
from dataclasses import dataclass
from statistics import median

from src.ban_catalog import effective_order


@dataclass(frozen=True)
class Tile:
    identity: str | None
    center: tuple[int, int]
    selected: bool | None
    confidence: float = 0.0
    # 对初始置顶头像的跟踪编号；被遮挡的 B/C 头像也可跟踪。
    previous: str | None = None
    size: tuple[int, int] = (0, 0)


@dataclass(frozen=True)
class Observation:
    timestamp: float
    phase: bool | None
    remaining: int | None
    stable: bool
    tiles: tuple[Tile, ...] = ()
    top: bool = False
    confirm_ready: bool = False
    free_slots: int | None = None  # 底部 x/N 的 x 是剩余名额，0/N 表示已选满。
    total_slots: int | None = None


@dataclass(frozen=True)
class Action:
    kind: str  # select / deselect / scroll / confirm
    identity: str = ""
    center: tuple[int, int] | None = None
    direction: int = 0  # +1 向下，-1 向上
    short_drag: bool = False
    fast_drag: bool = False


class BanEngine:
    def __init__(self, targets, count, base_order):
        if not 1 <= len(targets) <= count or len(set(targets)) != len(targets) or not 2 <= count <= 5:
            raise ValueError("本局目标不能为空、重复或超过实际名额")
        self.priority = list(targets)
        self.targets = set(targets)
        self.count = count
        self.base_order = list(base_order)
        self.order = list(base_order)
        self.status = "等待下一次 Ban 阶段"
        self.selected = set()
        self.retained = set()
        self.anchor_ids = {}
        self.pinned = []
        self.pending = None
        self.pending_at = 0.0
        self.card_released_at = None
        self.started_at = None
        self.deadline = None
        self.saw_outside = False
        self.initialized = False
        self.finished = False
        self.confirmed = False
        self.cleanup_finished = False
        self.last_timestamp = -1.0
        self.events = []
        self.scroll_direction = 1
        self.scan_target = None
        self.scan_side = 0
        self.last_scroll_signature = None
        self.scroll_stalls = 0
        self.last_short_target = None

    def record(self, now, event, **values):
        self.events.append(dict(time=round(now - (self.started_at or now), 3), event=event, **values))

    def stop(self, reason="已停止"):
        self.status = reason
        self.finished = True
        self.pending = None

    def _key(self, tile):
        return self.anchor_ids.get(tile.previous, tile.previous or tile.identity)

    def full_match(self):
        return self.initialized and len(self.selected) == self.count and self.targets <= self.selected

    def _issue(self, action, now):
        self.pending = action
        self.pending_at = now
        self.record(now, "action_requested", kind=action.kind, identity=action.identity, direction=action.direction)
        return action

    def _scroll_to(self, candidates, tiles, now, at_top=False):
        # 沿当前方向扫完，再回找错过的目标。目录只用于导航。
        indices = {key: i for i, key in enumerate(self.order)}
        positions = [indices[t.identity] for t in tiles if t.identity in indices]
        ordered = sorted(candidates, key=indices.get, reverse=self.scroll_direction < 0)
        identifier = ordered[0]
        side, distance = 0, None
        if positions:
            lo, hi = min(positions), max(positions)
            # 已拥有的卡片会排到前面。用每张卡反推首位，避免单个乱序编号拉长视野。
            if len(positions) >= 6:
                offsets = [indices[t.identity] - i for i, t in enumerate(tiles) if t.identity in indices]
                origin = round(median(offsets))
                if sum(abs(offset-origin) <= 5 for offset in offsets) > len(offsets)/2:
                    lo, hi = origin, origin + len(tiles) - 1
            ahead = [key for key in ordered if
                     (indices[key] >= lo if self.scroll_direction > 0 else indices[key] <= hi)]
            identifier = ahead[0] if ahead else ordered[-1]
            target = indices[identifier]
            side = -1 if target < lo else 1 if target > hi else 0
            distance = max(lo-target, target-hi, 0)
        changed = identifier != self.scan_target
        if changed:
            self.scan_target, self.last_scroll_signature, self.scroll_stalls = identifier, None, 0
            if side:
                self.scroll_direction = side
        elif len(positions) >= 2 and side and self.scan_side != side:
            self.scroll_direction = side
        if len(positions) >= 2 or changed:
            self.scan_side = side
        signature = tuple((t.identity or t.previous, round(t.center[1]/20)) for t in tiles
                          if t.identity is not None or t.previous is not None)
        if len(signature) >= 4 and signature == self.last_scroll_signature:
            self.scroll_stalls += 1
            if self.scroll_stalls >= 2:
                self.scroll_direction *= -1
                self.scroll_stalls = 0
        else:
            self.scroll_stalls = 0
        self.last_scroll_signature = signature
        if at_top and self.scroll_direction < 0:
            self.scroll_direction = 1
        short = (distance is not None and distance <= 8 and self.scroll_stalls == 0
                 and self.last_short_target != identifier)
        self.last_short_target = identifier if short else None
        # 仅剩远处的漂泊带土时加快下滑。靠近目标或位置不确定时照常逐页找。
        fast = (candidates == {"A-110"} and self.scroll_direction == 1 and
                len(positions) >= 8 and distance is not None and distance >= 48 and
                self.scroll_stalls == 0 and not short)
        self.record(now, "navigation", target=identifier, distance=distance, fast_drag=fast,
                    visible_range=[lo, hi] if positions else None, short_drag=short)
        return self._issue(Action("scroll", direction=self.scroll_direction, short_drag=short, fast_drag=fast), now)

    def card_released(self, now):
        # Count from the actual mouse-up, not the older frame that requested it.
        self.card_released_at = self.pending_at = now

    def step(self, observation, now):
        if self.finished or observation.timestamp <= self.last_timestamp:
            return None
        self.last_timestamp = observation.timestamp
        # 陈旧或来自未来的帧均不可用于动作。
        if not 0 <= now - observation.timestamp <= .25:
            return None
        if observation.phase is None:
            return None
        if not observation.phase:
            self.saw_outside = True
            if self.started_at is not None:
                success = self.full_match()
                # 阶段结束可能来自自然超时，不能据此声称确认按钮点击成功。
                self.confirmed = False
                self.stop("已完成选择，Ban 阶段已结束" if success else "Ban 阶段已结束，未全部完成")
                self.record(now, "phase_exit", selected=sorted(self.selected), confirmed=self.confirmed)
            return None
        if not self.saw_outside:
            self.status = "已在 Ban 阶段：等待下一局开始，避免中途误接管"
            return None
        if observation.total_slots is not None and observation.total_slots != self.count:
            self.stop("本局 Ban 名额发生变化，已停止操作")
            self.record(now, "slot_count_changed", actual=observation.total_slots, detected=self.count)
            return None
        if self.started_at is None:
            self.started_at = observation.timestamp
            self.deadline = self.started_at + 13
            self.record(now, "phase_enter")
        if observation.remaining is not None:
            # 显示整数可能向上或向下取整，动作窗口只收紧、不延长。
            self.deadline = min(self.deadline, observation.timestamp + observation.remaining)
        if now >= self.deadline or observation.remaining == 0:
            self.stop("倒计时结束：已选满目标" if self.full_match() else "倒计时结束，未全部完成")
            self.record(now, "timeout", selected=sorted(self.selected))
            return None
        if observation.remaining is None or not observation.stable:
            self.status = "等待倒计时可读或滚动停稳"
            return None
        if observation.free_slots is None or not 0 <= observation.free_slots <= self.count:
            self.status = "等待剩余 Ban 位计数可读"
            return None
        tiles = observation.tiles
        if not self.initialized:
            ordered = sorted(tiles, key=lambda t: (t.center[1], t.center[0]))
            initial_count = self.count - observation.free_slots
            first = ordered[:initial_count]
            # 跨段位或 Ban 名额变化时，沿用的上一局选择可能未填满本局。
            # 从真实剩余名额确定置顶数量，不能把第 N 个普通头像也算成旧选择。
            if (not observation.top or not ordered or len(first) != initial_count or
                    any(t.selected is not True for t in first) or
                    (len(ordered) > initial_count and ordered[initial_count].selected is not False)):
                self.status = "等待核对顶部的上一局已选忍者"
                return None
            self.pinned = [t.identity or t.previous for t in first]
            if any(key is None for key in self.pinned) or len(set(self.pinned)) != initial_count:
                self.status = "置顶头像识别不完整"
                return None
            self.selected = set(self.pinned)
            # Freeze the initial identities even when the tracker first saw an obscured face.
            self.anchor_ids = {t.previous: key for t,key in zip(first,self.pinned) if t.previous}
            extras = [key for key in self.pinned if key not in self.targets]
            self.retained = set(extras[:self.count-len(self.targets)])
            self.record(now, "retained_defaults", identities=sorted(self.retained))
            self.order = effective_order(self.base_order, self.pinned)
            self.initialized = True
            self.record(now, "initial_selection", selected=self.pinned, free_slots=observation.free_slots)
        if self.pending:
            action = self.pending
            if action.kind == "confirm":
                if observation.free_slots != 0:
                    self.status = "确认反馈前剩余 Ban 位发生变化，等待核对"
                    return None
                self.status = "已发送确认，等待游戏反馈"
                if not observation.confirm_ready:
                    self.confirmed = True
                    self.stop("已选满目标，确认按钮已响应")
                    self.record(now, "confirm_feedback")
                elif now - self.pending_at >= .65:
                    self.pending = None  # 只有按钮仍可确认时才重试。
                return None
            if action.kind == "scroll":
                if now - self.pending_at < .16:
                    return None
                self.pending = None
            else:
                tile = next((t for t in tiles if abs(t.center[0]-action.center[0]) <= max(6, t.size[0]*.18) and
                             abs(t.center[1]-action.center[1]) <= max(6, t.size[1]*.18)), None)
                expected = action.kind == "select"
                # 校准要求选择不会重排；目标选中标记可能遮住头像，位置仅用于这一次反馈。
                identity_ok = tile and (tile.identity in (action.identity, None) or tile.previous == action.identity or
                                        (not expected and action.identity.startswith("previous-")))
                expected_size = len(self.selected) + (1 if expected else -1)
                counter_ok = observation.free_slots == self.count - expected_size
                if tile and identity_ok and tile.selected is expected and counter_ok:
                    if expected:
                        self.selected.add(action.identity)
                    else:
                        self.selected.discard(action.identity)
                    self.record(now, "selection_feedback", identity=action.identity, selected=expected,
                                free_slots=observation.free_slots, latency=round(now-self.pending_at, 3))
                    self.pending = None
                else:
                    self.status = "等待红圈与剩余 Ban 位计数一致"
                    if (observation.timestamp - self.pending_at >= .65 and tile and identity_ok
                            and tile.selected is (not expected)
                            and observation.free_slots == self.count - len(self.selected)):
                        # 不重复切换；只在后续再次观测到明确的旧状态时重新决策。
                        self.record(now, "click_unconfirmed", identity=action.identity,
                                    selected=tile.selected, free_slots=observation.free_slots,
                                    wait=round(observation.timestamp-self.pending_at, 3))
                        self.pending = None
                    return None
        if observation.free_slots != self.count - len(self.selected):
            self.status = "剩余 Ban 位计数与已核实选择不一致，等待画面确认"
            return None
        # Accept early feedback, but never chain another action on an animation frame.
        if self.card_released_at is not None and observation.timestamp - self.card_released_at < .20:
            self.status = "已核对选择，等待下一次操作"
            return None
        # Clear every obsolete selection while the initial pinned row is
        # visible. Never search for or select a new target before this ends.
        old = self.selected - self.targets - self.retained
        if old:
            self.status = f"先取消旧选择 · 剩余 {len(old)} 个，保留目标 {len(self.selected & self.targets)} 个"
            visible_old = [tile for tile in tiles if self._key(tile) in old and tile.selected is True]
            visible_old.sort(key=lambda tile: (tile.center[1], tile.center[0]))
            if visible_old:
                tile = visible_old[0]
                return self._issue(Action("deselect", self._key(tile), tile.center), now)
            self.status = f"返回旧选择位置，继续取消剩余 {len(old)} 个"
            return self._scroll_to(old, tiles, now, observation.top)
        if not self.cleanup_finished:
            self.cleanup_finished = True
            self.scan_target = None
            self.scroll_direction = 1
            self.scan_side = 0
            self.last_scroll_signature = None
            self.scroll_stalls = 0
            self.record(now, "old_selection_cleared", preserved_targets=sorted(self.selected & self.targets))
        self.status = f"连续选择目标 · {len(self.selected & self.targets)}/{len(self.targets)}"
        if self.targets <= self.selected:
            if not self.full_match() or observation.free_slots != 0:
                self.status = f"预选已完成，还剩 {observation.free_slots} 个空位，请手动补选并锁定"
                return None
            if observation.confirm_ready:
                return self._issue(Action("confirm"), now)
            self.status = "目标已选满，等待确认按钮"
            return None
        missing = self.targets - self.selected
        available = [t for t in tiles if t.identity in missing and t.selected is False]
        if available:
            tile = min(available, key=lambda t: (t.center[1], t.center[0]))
            return self._issue(Action("select", tile.identity, tile.center), now)
        return self._scroll_to(missing, tiles, now, observation.top)
