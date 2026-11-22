"""Snapshot-driven explorer using cost, reward, and patrol-time planning."""
from heapq import heappush, heappop
from src.api import WorldAction, WorldActionType, WorldSnapshot, Position

_MOVES = (
    (WorldActionType.MOVE_NORTH, (-1, 0)),
    (WorldActionType.MOVE_SOUTH, (1, 0)),
    (WorldActionType.MOVE_WEST, (0, -1)),
    (WorldActionType.MOVE_EAST, (0, 1)),
)
_MAX_SEARCH_STATES = 150_000
_MAX_REWARD_ITEMS = 10


class AgentController:
    def __init__(self) -> None:
        pass

    def choose_action(self, state: WorldSnapshot, agent_id: str) -> WorldAction:
        if type(state) is not WorldSnapshot or type(agent_id) is not str:
            raise TypeError("choose_action expects a WorldSnapshot and agent_id string.")

        allowed = set(state.allowed_actions)
        level = state.level
        position = state.agent_position
        turn = state.turn
        cap = state.max_turns
        deadline = state.deadline_turn
        terrain = state.terrain
        defeated = set(state.defeated_enemy_ids)
        collected = set(state.collected_artifact_ids)

        patrols = tuple(level.patrols)
        patrol_ids = {p.enemy_id for p in patrols}
        observations = {o.enemy_id: o for o in state.enemy_observations}

        # Use the current observations for remaining static blockers.
        enemies = []
        for enemy in level.enemies:
            if enemy.enemy_id in defeated or enemy.enemy_id in patrol_ids:
                continue
            obs = observations.get(enemy.enemy_id)
            if obs is not None:
                if obs.position is None or obs.phase is not None:
                    continue
                enemy_position = obs.position
            else:
                enemy_position = enemy.position
            enemies.append((enemy, enemy_position))

        # Rewards with no value cannot improve the score, so omit them. A bounded
        # reward mask keeps search practical for unusually large custom worlds.
        artifacts = [a for a in level.artifacts
                     if a.artifact_id not in collected and a.value > 0]
        artifacts.sort(key=lambda a: (-a.value, a.artifact_id))
        artifacts = artifacts[:_MAX_REWARD_ITEMS]

        enemy_bits = {enemy.enemy_id: 1 << i for i, (enemy, _) in enumerate(enemies)}
        artifact_bits = {artifact.artifact_id: 1 << i for i, artifact in enumerate(artifacts)}
        artifact_at = {}
        for artifact in artifacts:
            cell = (artifact.position.row, artifact.position.column)
            artifact_at.setdefault(cell, []).append(artifact)

        start = (position.row, position.column, turn, 0, 0)
        has_patrols = bool(patrols)
        # Without patrols, an earlier arrival at the same position and entity
        # masks dominates a later one. Patrol worlds require exact logical time.
        def key_for(node):
            r, c, t, enemy_mask, artifact_mask = node
            return (r, c, t, enemy_mask, artifact_mask) if has_patrols else (r, c, enemy_mask, artifact_mask)

        distances = {key_for(start): (0, turn)}
        first_action = {start: None}
        heap = [(0, turn, start)]
        best_candidate = None  # (score, -cost, -turn, first action)
        expanded = 0

        while heap and expanded < _MAX_SEARCH_STATES:
            cost, t, node = heappop(heap)
            r, c, node_turn, enemy_mask, artifact_mask = node
            k = key_for(node)
            known = distances.get(k)
            if known is None or known != (cost, node_turn):
                continue
            expanded += 1

            # EXIT is an explicit action and is accepted before patrol/deadline
            # post-action checks. It still consumes one turn under the hard cap.
            if (r, c) == (state.exit_position.row, state.exit_position.column) and \
                    WorldActionType.EXIT in allowed and node_turn < cap:
                total_cost = cost + 1
                reward = sum(a.value for a in artifacts if artifact_mask & artifact_bits[a.artifact_id])
                excess = max(0, total_cost - state.baseline_cost)
                score = (0 if excess >= state.zero_score_excess else
                         max(0, state.base_points + reward - state.deduction_rate * excess))
                candidate = (score, -total_cost, -node_turn, first_action[node])
                if best_candidate is None or candidate[:3] > best_candidate[:3]:
                    best_candidate = candidate

            if node_turn >= cap or (deadline is not None and node_turn >= deadline):
                continue

            # Movement: destination floor and free at action start, then safe
            # from the patrol's next position after the accepted action.
            for action_type, (dr, dc) in _MOVES:
                if action_type not in allowed:
                    continue
                nr, nc = r + dr, c + dc
                q = Position(nr, nc)
                if not terrain.is_traversable(q):
                    continue
                if self._occupied((nr, nc), node_turn, enemy_mask, enemies, enemy_bits, patrols):
                    continue
                nt = node_turn + 1
                if nt >= cap or (deadline is not None and nt >= deadline):
                    continue
                if self._patrol_occupies((nr, nc), nt, patrols):
                    continue
                nxt = (nr, nc, nt, enemy_mask, artifact_mask)
                self._relax(cost + 1, node, nxt, (action_type, None), first_action,
                            distances, heap, key_for)

            # Engage an adjacent static enemy. Engagement is a separate action
            # and leaves the explorer in place, so the next planned move enters.
            if WorldActionType.ENGAGE in allowed:
                for enemy, ep in enemies:
                    bit = enemy_bits[enemy.enemy_id]
                    if enemy_mask & bit:
                        continue
                    if abs(ep.row - r) + abs(ep.column - c) != 1:
                        continue
                    nt = node_turn + 1
                    if nt >= cap or (deadline is not None and nt >= deadline):
                        continue
                    if self._patrol_occupies((r, c), nt, patrols):
                        continue
                    nxt = (r, c, nt, enemy_mask | bit, artifact_mask)
                    self._relax(cost + 1 + enemy.encounter_penalty, node, nxt,
                                (WorldActionType.ENGAGE, enemy.enemy_id), first_action,
                                distances, heap, key_for)

            # Explicit collection is planned only when it can improve the final
            # score. It costs one action and leaves the explorer on this tile.
            if WorldActionType.COLLECT in allowed:
                for artifact in artifact_at.get((r, c), ()):
                    bit = artifact_bits[artifact.artifact_id]
                    if artifact_mask & bit:
                        continue
                    nt = node_turn + 1
                    if nt >= cap or (deadline is not None and nt >= deadline):
                        continue
                    if self._patrol_occupies((r, c), nt, patrols):
                        continue
                    nxt = (r, c, nt, enemy_mask, artifact_mask | bit)
                    self._relax(cost + 1, node, nxt, (WorldActionType.COLLECT, artifact.artifact_id),
                                first_action, distances, heap, key_for)

            # Waiting is only useful for synchronizing with patrols. On static
            # maps it is dominated by reaching the same state sooner.
            if has_patrols and WorldActionType.WAIT in allowed:
                nt = node_turn + 1
                if nt < cap and (deadline is None or nt < deadline) and \
                        not self._patrol_occupies((r, c), nt, patrols):
                    nxt = (r, c, nt, enemy_mask, artifact_mask)
                    self._relax(cost + 1, node, nxt, (WorldActionType.WAIT, None),
                                first_action, distances, heap, key_for)

        if best_candidate is not None:
            planned = best_candidate[3]
            if planned is None:
                return WorldAction(WorldActionType.EXIT)
            action_type, target_id = planned
            return WorldAction(action_type, target_id=target_id)

        # Defensive fallback for malformed/unusually constrained snapshots.
        if WorldActionType.WAIT in allowed and not self._patrol_occupies(
                (position.row, position.column), turn + 1, patrols):
            return WorldAction.wait()
        for action_type, (dr, dc) in _MOVES:
            q = Position(position.row + dr, position.column + dc)
            if action_type in allowed and terrain.is_traversable(q) and not self._occupied(
                    (q.row, q.column), turn, 0, enemies, enemy_bits, patrols):
                if not self._patrol_occupies((q.row, q.column), turn + 1, patrols):
                    return WorldAction(action_type)
        raise RuntimeError("No safe legal action is available in the current snapshot.")

    @staticmethod
    def _relax(new_cost, parent, node, action, first_action, distances, heap, key_for):
        key = key_for(node)
        old = distances.get(key)
        candidate = (new_cost, node[2])
        if old is None or candidate < old:
            distances[key] = candidate
            first_action[node] = action if first_action[parent] is None else first_action[parent]
            heappush(heap, (new_cost, node[2], node))

    @staticmethod
    def _patrol_occupies(cell, turn, patrols):
        for patrol in patrols:
            p = patrol.positions[(patrol.initial_phase + turn) % patrol.period]
            if (p.row, p.column) == cell:
                return True
        return False

    @classmethod
    def _occupied(cls, cell, turn, enemy_mask, enemies, bits, patrols):
        if cls._patrol_occupies(cell, turn, patrols):
            return True
        return any(not enemy_mask & bits[enemy.enemy_id] and
                   (position.row, position.column) == cell for enemy, position in enemies)
