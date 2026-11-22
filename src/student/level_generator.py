"""Assemble complete initial levels from an injected terrain provider."""
from random import Random
from collections import deque
from src.api import (LevelDefinition, LevelSpecification, TerrainGeneratorContract,
    Position, CharacterDefinition, ArtifactDefinition, EnemyDefinition, GenerationFailure,
    TerrainTopology)

_DELTAS=((-1,0),(1,0),(0,-1),(0,1))

class LevelGenerator:
    def __init__(self, terrain_generator: TerrainGeneratorContract) -> None:
        if terrain_generator is None or not callable(getattr(terrain_generator,"generate_terrain",None)):
            raise TypeError("terrain_generator must implement generate_terrain(specification, seed).")
        self._terrain_generator=terrain_generator

    def generate_level(self, specification: LevelSpecification, seed: int) -> LevelDefinition:
        if type(specification) is not LevelSpecification or type(seed) is not int or seed<0:
            raise TypeError("Expected LevelSpecification and nonnegative integer seed.")
        s=specification; rng=Random(seed)
        last_error="No candidate satisfied the level requirements."
        for attempt in range(s.max_attempts):
            # Derive attempt seeds locally, preserving determinism for the same input.
            terrain_seed=seed+attempt
            try: terrain=self._terrain_generator.generate_terrain(s.terrain_spec,terrain_seed)
            except Exception as exc:
                last_error=f"Terrain generation failed: {exc}"
                continue
            cells=[(r,c) for r,row in enumerate(terrain.terrain_rows) for c,ch in enumerate(row) if ch=='.']
            if len(cells)<2: continue
            graph={p:[(p[0]+dr,p[1]+dc) for dr,dc in _DELTAS if (p[0]+dr,p[1]+dc) in cells] for p in cells}
            leaves=[p for p in cells if len(graph[p])==1]
            endpoints=leaves if s.terrain_spec.topology in (TerrainTopology.STRAIGHT_PATH,TerrainTopology.BENT_PATH,TerrainTopology.BRANCHING_TREE) else cells
            if len(endpoints)<2: continue
            pairs=[]
            for start in endpoints:
                distances=self._distances(graph,start)
                for exitp in endpoints:
                    if exitp!=start and exitp in distances and s.min_route_moves<=distances[exitp]<=s.max_route_moves:
                        pairs.append((start,exitp,distances[exitp]))
            if not pairs: continue
            start,exitp,_=rng.choice(pairs)
            branch=sum(len(nbrs)>=3 for nbrs in graph.values())
            dead=sum(len(nbrs)==1 for nbrs in graph.values())
            if branch<s.min_branch_tiles or dead>s.max_dead_end_tiles: continue
            if s.require_alternate_path and not self._alternate(graph,start,exitp): continue
            # Artifacts may use either endpoint only when permitted. Enemies
            # must never occupy the start (the public validator forbids this),
            # and may use the exit only when endpoint placement is permitted.
            artifact_pool=[p for p in cells if s.allow_entities_on_endpoints or p not in (start,exitp)]
            enemy_pool=[p for p in cells if p!=start and (s.allow_entities_on_endpoints or p!=exitp)]
            if s.allow_entity_overlap:
                if (s.artifact_count and not artifact_pool) or (s.enemy_count and not enemy_pool): continue
                artifact_positions=[rng.choice(artifact_pool) for _ in range(s.artifact_count)]
                enemy_positions=[rng.choice(enemy_pool) for _ in range(s.enemy_count)]
            else:
                artifact_candidates=artifact_pool[:];rng.shuffle(artifact_candidates)
                artifact_positions=artifact_candidates[:s.artifact_count]
                remaining=[p for p in enemy_pool if p not in artifact_positions]
                rng.shuffle(remaining)
                enemy_positions=remaining[:s.enemy_count]
            if len(artifact_positions)!=s.artifact_count or len(enemy_positions)!=s.enemy_count:continue
            artifacts=tuple(ArtifactDefinition(f"artifact-{i}",Position(*p),rng.randint(s.artifact_value_min,s.artifact_value_max)) for i,p in enumerate(artifact_positions))
            enemies=tuple(EnemyDefinition(f"enemy-{i}",Position(*p),rng.randint(s.enemy_penalty_min,s.enemy_penalty_max)) for i,p in enumerate(enemy_positions))
            try:
                return LevelDefinition(level_id=s.level_id,profile_id=s.profile_id,seed=seed,terrain=terrain,
                    start=Position(*start),exit=Position(*exitp),character=CharacterDefinition(s.agent_id),artifacts=artifacts,enemies=enemies)
            except (TypeError,ValueError) as exc: last_error=str(exc)
        raise GenerationFailure("LevelGenerator",f"Could not generate an acceptable level within max_attempts. {last_error}")

    @staticmethod
    def _distances(graph,start):
        d={start:0};q=deque([start])
        while q:
            p=q.popleft()
            for n in graph[p]:
                if n not in d:d[n]=d[p]+1;q.append(n)
        return d

    @staticmethod
    def _alternate(graph,start,exitp):
        # A second simple route exists if deleting any edge of one route leaves connectivity.
        route=[];parent={start:None};q=deque([start])
        while q and exitp not in parent:
            p=q.popleft()
            for n in graph[p]:
                if n not in parent:parent[n]=p;q.append(n)
        if exitp not in parent:return False
        p=exitp
        while p is not None:route.append(p);p=parent[p]
        route.reverse()
        for a,b in zip(route,route[1:]):
            seen={start};q=deque([start])
            while q:
                p=q.popleft()
                for n in graph[p]:
                    if (p==a and n==b) or (p==b and n==a):continue
                    if n not in seen:seen.add(n);q.append(n)
            if exitp in seen:return True
        return False
