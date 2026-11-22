"""Deterministic connected terrain generation using the public specification."""
from random import Random
from src.api import Terrain, TerrainGenerationSpec, TerrainTopology, GenerationFailure

_DELTAS = ((-1,0),(1,0),(0,-1),(0,1))

class TerrainGenerator:
    def __init__(self) -> None: pass

    def generate_terrain(self, specification: TerrainGenerationSpec, seed: int) -> Terrain:
        if type(specification) is not TerrainGenerationSpec or type(seed) is not int or seed < 0:
            raise TypeError("Expected TerrainGenerationSpec and a nonnegative integer seed.")
        s, rng = specification, Random(seed)
        if s.topology != TerrainTopology.GENERAL and s.min_open_tiles < 2:
            minimum = 2 if s.topology in (TerrainTopology.STRAIGHT_PATH,TerrainTopology.BENT_PATH) else 4
            if s.max_open_tiles < minimum:
                raise GenerationFailure("TerrainGenerator", "Open-tile bounds are too small for the requested topology.")
        lower=s.min_open_tiles
        if s.topology is TerrainTopology.BRANCHING_TREE: lower=max(lower,4)
        if s.topology in (TerrainTopology.STRAIGHT_PATH,TerrainTopology.BENT_PATH): lower=max(lower,2)
        if lower>s.max_open_tiles:
            raise GenerationFailure("TerrainGenerator", "No open-tile count fits the requested topology.")
        count=rng.randint(lower,s.max_open_tiles)
        for _ in range(s.max_attempts):
            if s.topology is TerrainTopology.STRAIGHT_PATH:
                cells=self._straight(s.rows,s.columns,count,rng)
            elif s.topology is TerrainTopology.BENT_PATH:
                cells=self._bent(s.rows,s.columns,count,rng)
            elif s.topology is TerrainTopology.BRANCHING_TREE:
                cells=self._tree(s.rows,s.columns,count,rng)
            elif count==0:
                cells=set()
            else:
                cells=self._connected(s.rows,s.columns,count,rng)
            if cells is None: continue
            grid=[['#']*s.columns for _ in range(s.rows)]
            for r,c in cells: grid[r][c]='.'
            terrain=Terrain(tuple(''.join(row) for row in grid))
            if self._valid(terrain,s): return terrain
        raise GenerationFailure("TerrainGenerator", "Could not produce a valid terrain within max_attempts.")

    @staticmethod
    def _straight(rows,cols,n,rng):
        opts=[]
        if n<=cols: opts.append((0,rng.randrange(rows),rng.randrange(cols-n+1)))
        if n<=rows: opts.append((1,rng.randrange(cols),rng.randrange(rows-n+1)))
        if not opts: return None
        axis,fixed,start=rng.choice(opts)
        return {(fixed,start+i) for i in range(n)} if axis==0 else {(start+i,fixed) for i in range(n)}

    @staticmethod
    def _bent(rows,cols,n,rng):
        if rows<2 or cols<2 or n<3: return None
        for _ in range(100):
            r,c=rng.randrange(rows),rng.randrange(cols)
            first_horizontal=rng.choice((True,False)); sign1=rng.choice((-1,1)); sign2=rng.choice((-1,1))
            h=rng.randint(1,n-2); v=n-1-h
            if first_horizontal:
                if not(0<=c+sign1*h<cols and 0<=r+sign2*v<rows): continue
                p=[(r,c+i*sign1) for i in range(h+1)]+[(r+i*sign2,c+sign1*h) for i in range(1,v+1)]
            else:
                if not(0<=r+sign1*h<rows and 0<=c+sign2*v<cols): continue
                p=[(r+i*sign1,c) for i in range(h+1)]+[(r+sign1*h,c+i*sign2) for i in range(1,v+1)]
            return set(p)
        return None

    @staticmethod
    def _connected(rows,cols,n,rng):
        cells={(rng.randrange(rows),rng.randrange(cols))}
        while len(cells)<n:
            frontier=[(r+dr,c+dc) for r,c in cells for dr,dc in _DELTAS if 0<=r+dr<rows and 0<=c+dc<cols and (r+dr,c+dc) not in cells]
            if not frontier:return None
            cells.add(rng.choice(frontier))
        return cells

    @staticmethod
    def _tree(rows,cols,n,rng):
        for _ in range(80):
            cells={(rng.randrange(rows),rng.randrange(cols))}
            while len(cells)<n:
                # Add only a cell adjacent to exactly one current tile to avoid cycles.
                frontier=set()
                for r,c in cells:
                    for dr,dc in _DELTAS:
                        p=(r+dr,c+dc)
                        if 0<=p[0]<rows and 0<=p[1]<cols and p not in cells and sum((p[0]+x,p[1]+y) in cells for x,y in _DELTAS)==1:
                            frontier.add(p)
                if not frontier: break
                cells.add(rng.choice(tuple(frontier)))
            if len(cells)==n and any(sum((r+dr,c+dc) in cells for dr,dc in _DELTAS)>=3 for r,c in cells):return cells
        return None

    @staticmethod
    def _valid(t,s):
        cells={(r,c) for r,row in enumerate(t.terrain_rows) for c,ch in enumerate(row) if ch=='.'}
        if not s.min_open_tiles<=len(cells)<=s.max_open_tiles:return False
        if not cells:return s.topology is TerrainTopology.GENERAL
        seen={next(iter(cells))}; todo=list(seen)
        while todo:
            r,c=todo.pop()
            for dr,dc in _DELTAS:
                p=(r+dr,c+dc)
                if p in cells and p not in seen:seen.add(p);todo.append(p)
        if seen!=cells:return False
        deg={p:sum((p[0]+dr,p[1]+dc) in cells for dr,dc in _DELTAS) for p in cells}
        top=s.topology
        if top is TerrainTopology.GENERAL:return True
        if top in (TerrainTopology.STRAIGHT_PATH,TerrainTopology.BENT_PATH):
            simple=len(cells)>=2 and sum(d==1 for d in deg.values())==2 and all(d in (1,2) for d in deg.values())
            axis=(len({r for r,c in cells})==1 or len({c for r,c in cells})==1)
            return simple and (axis if top is TerrainTopology.STRAIGHT_PATH else not axis)
        return sum(deg.values())//2==len(cells)-1 and any(d>=3 for d in deg.values())
