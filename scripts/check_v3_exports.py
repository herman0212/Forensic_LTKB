"""Smoke-test the existing JPEG analysis and export paths without rewriting V3 evidence."""

from main import active_model, analyze_images, export_json, export_pdf
from pypdf import PdfReader
from scripts.collect_vision import ROOT, load
from scripts.prioritize_vision_test import OUT
from scripts.survey_metadata import write_json
from scripts.v3_dataset import MANIFEST


def main():
    rows = [row for row in load(MANIFEST) if row['split'] == 'validation']
    chosen = [next(row for row in rows if row['label'] == 'original'),
              next(row for row in rows if row.get('scenario') == 'M04')]
    output = analyze_images([ROOT/row['relative_path'] for row in chosen], active_model('IF-V3'))
    if any(row['status'] != 'success' or row['integrity'] != 'PASS' for row in output['results']):
        raise RuntimeError('Phân tích và SHA-256 không đạt')
    folder = OUT/'software'
    folder.mkdir(parents=True, exist_ok=True)
    export_json(folder/'validation_examples.json', output)
    export_pdf(folder/'validation_examples.pdf', output)
    payload = load(folder/'validation_examples.json')
    content = PdfReader(folder/'validation_examples.pdf')
    text = '\n'.join(page.extract_text() for page in content.pages)
    assert len(payload['results']) == 2 and 'IF-V3' in text and 'SHA-256' in text
    write_json(folder/'export_receipt.json', dict(json='PASS', pdf='PASS', images=2, pages=len(content.pages),
               hash_equal=2, model='IF-V3', scope='validation_examples'))
    print(f'Hai JPEG Validation, {len(content.pages)} trang PDF.')


if __name__ == '__main__':
    main()
