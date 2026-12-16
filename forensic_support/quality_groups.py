"""Sổ nhóm đã xác minh, tách khỏi phép tính pHash và đặc trưng mô hình."""

def reviewed_groups(entries, reviews):
    """Chỉ hợp nhất các họ có xác nhận gắn với SHA-256 của đúng hai ảnh."""
    by_id = {row['image_id']: row for row in entries}
    links, stale = {}, []

    def top(family):
        while family in links:
            family = links[family]
        return family

    for review in reviews:
        ids = review.get('image_ids', [])
        if len(ids) != 2 or any(item not in by_id for item in ids):
            stale.append(review)
            continue
        a, b = (by_id[item] for item in ids)
        if review.get('sha256') != [a['current_sha256'], b['current_sha256']]:
            stale.append(review)
            continue
        if review.get('decision') not in {'same_scene', 'near_duplicate'}:
            continue
        first, second = (top(row.get('parent_id') or row['image_id']) for row in (a, b))
        if first != second:
            low, high = sorted((first, second))
            links[high] = low
    groups = {}
    for row in entries:
        family = row.get('parent_id') or row['image_id']
        leader = top(family)
        if leader != family or leader in links.values():
            item = groups.setdefault(leader, dict(group_id=leader, parent_ids=set(), image_ids=[], splits=set()))
            item['parent_ids'].add(family)
            item['image_ids'].append(row['image_id'])
            item['splits'].add(row['split'])
    return [dict(group, parent_ids=sorted(group['parent_ids']), splits=sorted(group['splits']))
            for _, group in sorted(groups.items())], stale

