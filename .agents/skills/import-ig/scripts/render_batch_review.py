"""Render a reviewed source inventory; read-only, never imports or approves."""
import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from restfinder.matching import TYPE_PRIORITY
from restfinder.social_video import inspect_draft, validate_draft


def render(inventory):
    sections, sources, paths = [], [], []
    for item in sorted(inventory, key=lambda row: row['line']):
        entry = dict(item)
        body = [f"## {item['line']}. {item['url']}", item.get('reason', '')]
        selected = []
        if item.get('draft'):
            path = Path(item['draft']).resolve()
            raw = path.read_bytes()
            draft = json.loads(raw)
            selected = [v for v in draft['venues'] if v.get('selected', True)]
            if item['classification'] == 'ready':
                if not item.get('reviewed') or not selected:
                    raise ValueError(f"Source {item['line']} is not a reviewed nonempty draft")
                if any(v['resolution']['status'] not in ('matched', 'fallback') for v in selected):
                    raise ValueError(f"Source {item['line']} has unresolved selected venues")
                validate_draft(draft)
                paths.append(str(path))
            entry.update(draft=str(path), sha256=hashlib.sha256(raw).hexdigest())
            body += [f"Status: {item['classification']}. Selected venues: {len(selected)}. Media items: {draft.get('media_item_count', 'unknown')}.", inspect_draft(draft)]
            for venue in draft['venues']:
                resolution = venue['resolution']
                proposed, current = venue.get('type'), resolution.get('current_type')
                if not venue.get('selected', True):
                    action = 'Excluded; no import action.'
                elif resolution['status'] == 'fallback':
                    action = f'Upsert fallback as {proposed}; add source reference.'
                elif TYPE_PRIORITY.get(current, 0) >= TYPE_PRIORITY.get(proposed, 0):
                    action = f'Keep {current}; add source reference.'
                else:
                    action = f'Set type {current or "unset"} → {proposed}; add source reference.'
                body += [f"**{venue['name']}** — {action}"]
                if resolution.get('latitude') is not None:
                    body += [f"Coordinates: {resolution['latitude']}, {resolution['longitude']}; {resolution.get('geocoder', 'reviewed')}."]
                for evidence in venue.get('evidence', []):
                    body.append(f"- {evidence.get('kind', 'evidence')}: {evidence.get('text', '')}")
                for note in (venue.get('review_note'), resolution.get('review_note')):
                    if note:
                        body.append('Review note: ' + note)
                if resolution.get('resolution_sources'):
                    body.append('Resolution sources: ' + ', '.join(resolution['resolution_sources']))
        else:
            body += ['Status: ' + item['classification']]
        if item.get('restaurants'):
            body += ['Existing restaurants: ' + ', '.join(f"{r['name']} ({r['restaurant_id']})" for r in item['restaurants'])]
        entry['selected_rows'] = len(selected)
        sources.append(entry)
        sections.append('\n\n'.join(filter(None, body)))
    counts = dict(sorted(Counter(s['classification'] for s in sources).items()))
    rows = sum(s['selected_rows'] for s in sources if s['classification'] == 'ready')
    summary = {'approved': False, 'ready_draft_count': len(paths), 'selected_row_count': rows,
               'counts': counts, 'candidate_paths': paths, 'sources': sources}
    header = ['# Restaurant import review',
              f'{len(sources)} sources. Approval covers {len(paths)} ready drafts and {rows} selected source–venue rows.',
              'No new restaurant imports have been approved by this artifact. Completed analysis metadata is stored separately.',
              'Counts: ' + ', '.join(f'{k}: {v}' for k, v in counts.items())]
    return '\n\n'.join(header + sections) + '\n', summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('inventory', type=Path, help='JSON source list: line, url, classification, optional reviewed/draft/reason/restaurants')
    parser.add_argument('--output', required=True, type=Path, help='Output filename stem for Markdown and JSON')
    args = parser.parse_args()
    markdown, summary = render(json.loads(args.inventory.read_text()))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.with_suffix('.md').write_text(markdown)
    args.output.with_suffix('.json').write_text(json.dumps(summary, indent=2, ensure_ascii=False) + '\n')
    print(json.dumps({k: v for k, v in summary.items() if k not in ('sources', 'candidate_paths')}))
