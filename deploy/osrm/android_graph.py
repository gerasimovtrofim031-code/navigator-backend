"""Export the little-endian OSRM 5.27.1 edge-expanded car graph for Android."""

import argparse
import struct
import sys
import tarfile
from array import array
from collections import defaultdict
from pathlib import Path
from tempfile import NamedTemporaryFile


def export(graph, target):
    if sys.byteorder != "little":
        raise ValueError("Requires little-endian OSRM files")

    def read(ext, name):
        with tarfile.open(f"{graph}.{ext}", "r:") as src:
            return src.extractfile(name).read()

    def words(ext, name):
        return memoryview(read(ext, name)).cast("I")

    coords = read("nbg_nodes", "/common/nbn_data/coordinates")
    index = words("geometry", "/common/segment_data/index")
    points = words("geometry", "/common/segment_data/nodes")
    nodes = words("ebg_nodes", "/common/ebg_node_data/nodes")
    annotations = read("ebg_nodes", "/common/ebg_node_data/annotations")
    props = read("properties", "/common/properties")
    classes = [props[i:i+256].split(b"\0")[0] for i in range(276, 2324, 256)]
    toll = 1 << classes.index(b"toll") if b"toll" in classes else 0
    durations = words("enw", "/extractor/edge_based_node_durations")
    turns = read("edges", "/common/turn_data/turn_instructions")
    edges = read("ebg", "/common/edge_based_edge_list")
    count = len(durations)
    if len(nodes) != count * 3 or len(edges) != 24 * len(turns):
        raise ValueError("Unexpected OSRM format")
    if read("edges", "/common/connectivity_checksum") != read("ebg", "/common/connectivity_checksum"):
        raise ValueError("Mismatched OSRM graph files")

    # CSR adjacency. Each OSRM vertex represents one directed stretch of road.
    offsets = array("I", [0]) * (count + 1)
    for (source,) in struct.iter_unpack("<I20x", edges):
        offsets[source + 1] += 1
    for i in range(count):
        offsets[i + 1] += offsets[i]
    arcs = bytearray(12 * len(turns))
    cursor = offsets[:]
    first = array("I")
    last = array("I")
    vertices = bytearray()
    shape = bytearray()
    grid = defaultdict(lambda: array("I"))
    for i in range(count):
        geom, component, annotation = nodes[3*i:3*i+3]
        g = geom & 0x7fffffff
        ids = points[index[g]:index[g+1]]
        if not geom >> 31:
            ids = ids[::-1]
        first.append(ids[0])
        last.append(ids[-1])
        flags = int(bool(annotations[(annotation & 0x7fffffff)*8+6] & toll))
        vertices.extend(struct.pack("<4I", len(shape)//8, offsets[i], durations[i], flags))
        previous = None
        for node in ids:
            shape.extend(coords[node*8:node*8+8])
            x, y = struct.unpack_from("<ii", coords, node*8)
            cell = x // 10000, y // 10000
            # Do not snap to tiny disconnected components.
            if not component >> 31 and cell != previous:
                a, b = previous or cell
                for col in range(min(a, cell[0]), max(a, cell[0])+1):
                    for row in range(min(b, cell[1]), max(b, cell[1])+1):
                        bucket = grid[col * 10000 + row]
                        if not bucket or bucket[-1] != i:
                            bucket.append(i)
            previous = cell
    vertices.extend(struct.pack("<4I", len(shape)//8, len(turns), 0, 0))
    for a, b, turn, weight, _, packed in struct.iter_unpack("<6I", edges):
        if last[a] != first[b] or packed >> 30 != 1 or packed & (1 << 29):
            raise ValueError("Invalid directed edge")
        duration = packed & 0x3fffffff
        struct.pack_into("<3I", arcs, 12*cursor[a], b, duration, turns[turn])
        cursor[a] += 1

    target.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=target.parent, delete=False) as out:
        out.write(struct.pack("<4s4I", b"NVG1", count, len(turns), len(shape)//8, len(grid)))
        out.write(vertices)
        out.write(arcs)
        out.write(shape)
        pos = 0
        for key in sorted(grid):
            out.write(struct.pack("<3I", key, pos, len(grid[key])))
            pos += len(grid[key])
        for key in sorted(grid):
            grid[key].tofile(out)
    Path(out.name).replace(target)
    print(target, count, "directed roads,", len(turns), "turns")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("graph", type=Path)
    parser.add_argument("target", type=Path)
    args = parser.parse_args()
    export(args.graph, args.target)
