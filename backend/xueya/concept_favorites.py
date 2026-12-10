"""Account-scoped favorites of graph concept nodes; reads never dispatch model work.

A favorite is bound to the stable identity triple (courseId, documentId, nodeId):
the entity id is derived from that triple, so re-favoriting one node updates a
single record instead of duplicating rows. Display fields (label, materialTitle,
themePath) are always derived from the current server-side graph at write time;
client-supplied display fields are never trusted. Availability is recomputed on
every read from the live graph: the concept node must still exist and remain
reachable from the referenced document along current edges. themePath is read
optionally because theme layers are attached by a separate module that may not
have run for a given graph yet.
"""
from .common import digest, identifier, require, utc_now

MAX_THEME_PATH = 20


def _loader(materials, account, owner):
    """Per-request graph cache: one corpus read per distinct courseId."""
    cache = {}

    def load(course_id):
        if course_id not in cache:
            try:
                graph = materials.corpus.read(account, owner, course_id)
            except Exception:
                # A missing course or any graph read failure only marks the
                # affected favorites unavailable; the listing itself stays 200.
                graph = None
            concepts, titles, adjacency = {}, {}, {}
            if isinstance(graph, dict):
                for node in graph.get('nodes') or []:
                    if isinstance(node, dict) and isinstance(node.get('id'), str) and node.get('kind') == 'concept':
                        concepts[node['id']] = node
                for document in graph.get('documents') or []:
                    if isinstance(document, dict) and isinstance(document.get('id'), str):
                        titles[document['id']] = document.get('title') or document.get('name') or ''
                for edge in graph.get('edges') or []:
                    if isinstance(edge, dict) and isinstance(edge.get('source'), str) and isinstance(edge.get('target'), str):
                        adjacency.setdefault(edge['source'], []).append(edge['target'])
            cache[course_id] = (concepts, titles, adjacency)
        return cache[course_id]

    return load


def _theme_path(node):
    path = node.get('themePath')
    if isinstance(path, list):
        return [part for part in path if isinstance(part, str)][:MAX_THEME_PATH]
    return []


def _reachable(adjacency, document_id, node_id):
    seen, queue = {document_id}, [document_id]
    while queue:
        for target in adjacency.get(queue.pop(), ()):
            if target == node_id:
                return True
            if target not in seen:
                seen.add(target)
                queue.append(target)
    return False


def _available(load, favorite):
    concepts, _, adjacency = load(favorite['courseId'])
    node = concepts.get(favorite['nodeId'])
    return node is not None and _reachable(adjacency, favorite['documentId'], favorite['nodeId'])


def _item(row):
    return {'id': row['id'], 'courseId': row.get('courseId'), 'documentId': row.get('documentId'),
            'nodeId': row.get('nodeId'), 'label': row.get('label'), 'materialTitle': row.get('materialTitle'),
            'themePath': row.get('themePath') or [], 'favoritedAt': row.get('favoritedAt')}


def listing(materials, account, owner, load=None):
    """All favorites of one account, newest first, each with live availability."""
    scope = materials.service._scope(account)
    load = load or _loader(materials, account, owner)
    favorites = []
    for row in materials.p.repo.all(scope, 'favorite'):
        favorite = _item(row)
        favorite['available'] = _available(load, favorite)
        favorites.append(favorite)
    favorites.sort(key=lambda favorite: (str(favorite['favoritedAt'] or ''), str(favorite['id'])), reverse=True)
    return {'favorites': favorites}


def toggle(materials, account, owner, value):
    course_id = identifier(value.get('courseId'))
    document_id = identifier(value.get('documentId'))
    node_id = identifier(value.get('nodeId'))
    favorite = value.get('favorite', True)
    require(type(favorite) is bool, 'INVALID_FAVORITE')
    scope = materials.service._scope(account)
    entity_id = 'fav-' + digest([course_id, document_id, node_id])[:40]
    load = _loader(materials, account, owner)
    if favorite:
        concepts, titles, adjacency = load(course_id)
        node = concepts.get(node_id)
        require(node is not None and _reachable(adjacency, document_id, node_id),
                'FAVORITE_TARGET_NOT_ACCESSIBLE')
        record = {'kind': 'concept-favorite', 'courseId': course_id, 'documentId': document_id,
                  'nodeId': node_id, 'label': str(node.get('label') or ''),
                  'materialTitle': str(titles.get(document_id) or ''),
                  'themePath': _theme_path(node), 'favoritedAt': utc_now()}
        existing = materials.p.repo.read(scope, 'favorite', entity_id, include_deleted=True)
        materials.p.repo.put(scope, 'favorite', entity_id, record, existing['version'] if existing else 0)
    else:
        existing = materials.p.repo.read(scope, 'favorite', entity_id)
        if existing is not None:  # Deleting an unknown record stays idempotently successful.
            materials.p.repo.put(scope, 'favorite', entity_id, existing['value'], existing['version'], deleted=True)
    saved = materials.p.repo.read(scope, 'favorite', entity_id)
    current = None
    if saved is not None:
        current = _item({**saved['value'], 'id': saved['id']})
        current['available'] = _available(load, current)
    return {'favorite': current, **listing(materials, account, owner, load)}
