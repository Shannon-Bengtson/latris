"""GraphML: a model map as the XML graph format most graph tools read and write (``operations/formats.py``).

A factor is a ``<node>`` with ``label``, ``kind`` and ``description``; a link is a directed ``<edge>`` with
``polarity``, ``weight``, ``kind``, ``confidence``, ``rationale`` and ``description``, each a ``<data>``
whose ``<key>`` names it (``attr.name``). A node with no label is named by its id. The format carries no
model type. A file with a document type declaration is refused: entities are never expanded.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Any

from pydantic import ValidationError

from latris.operations.formats import ModelFormat, Read, Written
from latris.operations.link_list import left_out
from latris.schema.build_spec import BuildSpec, SpecFactor, SpecLink

NS = "http://graphml.graphdrawing.org/xmlns"
NODE_DATA = ("label", "kind", "description")
EDGE_DATA = ("polarity", "weight", "kind", "confidence", "rationale", "description")
_TYPES = {"weight": "double"}


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _children(element: ET.Element, name: str) -> list[ET.Element]:
    return [child for child in element if _local(child.tag) == name]


def _data(element: ET.Element, names: dict[str, str], known: tuple[str, ...], unread: dict[str, int]) -> dict[str, str]:
    out: dict[str, str] = {}
    for data in _children(element, "data"):
        name = names.get(data.get("key", ""), data.get("key", "")).strip().lower()
        text = (data.text or "").strip()
        if name in known:
            if text:
                out[name] = text
        elif text or len(data):
            unread[name] = unread.get(name, 0) + 1
    return out


def _read(text: str, name: str) -> Read:
    if "<!DOCTYPE" in text or "<!ENTITY" in text:
        raise ValueError("the file has a document type declaration, which isn't read: remove it")
    try:
        root = ET.fromstring(text.lstrip("﻿"))  # noqa: S314 - no DTD (refused above), entities not expanded
    except ET.ParseError as exc:
        raise ValueError(f"not XML: {exc}") from exc
    if _local(root.tag) != "graphml":
        raise ValueError(f"not GraphML: the document is a <{_local(root.tag)[:40]}>, not a <graphml>")
    graphs = _children(root, "graph")
    if not graphs:
        raise ValueError("the GraphML file has no <graph>")
    graph = graphs[0]
    left: list[str] = []
    if len(graphs) > 1:
        left.append(f"{len(graphs) - 1} further graph(s): only the first is read")
    undirected = graph.get("edgedefault") == "undirected"
    names = {k.get("id", ""): str(k.get("attr.name") or k.get("id", "")) for k in _children(root, "key")}
    unread_nodes: dict[str, int] = {}
    unread_edges: dict[str, int] = {}
    labels: dict[str, str] = {}
    factors: list[SpecFactor] = []
    nested = 0
    for node in _children(graph, "node"):
        node_id = node.get("id")
        if not node_id:
            raise ValueError("a <node> has no id")
        if node_id in labels:
            raise ValueError(f"two nodes have the id {node_id[:60]!r}")
        nested += len(_children(node, "graph"))
        values = _data(node, names, NODE_DATA, unread_nodes)
        labels[node_id] = values.get("label", node_id)
        factors.append(_made(SpecFactor, {**values, "label": labels[node_id]}, f"node {node_id[:60]}"))
    links: list[SpecLink] = []
    undirected_edges = 0
    for number, edge in enumerate(_children(graph, "edge"), start=1):
        ends = (edge.get("source"), edge.get("target"))
        missing = [e for e in ends if e not in labels]
        if missing:
            raise ValueError(f"edge {number}: no node {str(missing[0])[:60]!r}")
        directed = edge.get("directed")
        undirected_edges += int(directed == "false" or (undirected and directed != "true"))
        values = _data(edge, names, EDGE_DATA, unread_edges)
        links.append(_made(SpecLink, {**values, "from": labels[str(ends[0])], "to": labels[str(ends[1])]},
                           f"edge {number} ({labels[str(ends[0])]} -> {labels[str(ends[1])]})"))
    left += [f"node data '{k}' ({n} node(s)): not read" for k, n in unread_nodes.items()]
    left += [f"edge data '{k}' ({n} edge(s)): not read" for k, n in unread_edges.items()]
    if undirected_edges:
        left.append(f"{undirected_edges} edge(s) have no direction: each is read as a link from its source to "
                    "its target")
    if nested:
        left.append(f"{nested} nested graph(s) inside nodes")
    if _children(graph, "hyperedge"):
        left.append(f"{len(_children(graph, 'hyperedge'))} hyperedge(s)")
    return Read(BuildSpec(made_in=name, origin="imported", factors=factors, links=links), left)


def _made(model: Any, values: dict[str, Any], where: str) -> Any:
    try:
        return model.model_validate(values)
    except ValidationError as exc:
        first = exc.errors()[0]
        raise ValueError(f"{where}: {'.'.join(str(p) for p in first['loc'])}: {first['msg']}") from exc


def _write(spec: BuildSpec) -> Written:
    ET.register_namespace("", NS)
    root = ET.Element(f"{{{NS}}}graphml")
    for scope, fields in (("node", NODE_DATA), ("edge", EDGE_DATA)):
        for name in fields:
            ET.SubElement(root, f"{{{NS}}}key", {"id": f"{scope[0]}_{name}", "for": scope, "attr.name": name,
                                                 "attr.type": _TYPES.get(name, "string")})
    graph = ET.SubElement(root, f"{{{NS}}}graph", {"id": "model", "edgedefault": "directed"})
    ids = {f.label: f"n{i}" for i, f in enumerate(spec.factors)}

    def add(parent: ET.Element, scope: str, name: str, value: Any) -> None:
        if value not in (None, ""):
            data = ET.SubElement(parent, f"{{{NS}}}data", {"key": f"{scope[0]}_{name}"})
            data.text = format(value, "g") if isinstance(value, float) else str(value)

    for factor in spec.factors:
        node = ET.SubElement(graph, f"{{{NS}}}node", {"id": ids[factor.label]})
        for name in NODE_DATA:
            add(node, "node", name, getattr(factor, name))
    for i, link in enumerate(spec.links):
        edge = ET.SubElement(graph, f"{{{NS}}}edge", {"id": f"e{i}", "source": ids[link.from_],
                                                      "target": ids[link.to]})
        for name in EDGE_DATA:
            add(edge, "edge", name, getattr(link, name))
    ET.indent(root)
    text = '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"
    return Written(text, left_out(spec, carried=EDGE_DATA, factor_values=True))


GRAPHML = ModelFormat(
    id="graphml", title="GraphML", extension="graphml",
    carries="The model map as a GraphML graph: each factor a node (label, kind, description), each link a "
            "directed edge (polarity, weight, kind, confidence, rationale, description).",
    read=_read, write=_write,
)
