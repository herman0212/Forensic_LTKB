"""Sinh biểu đồ từ số liệu có thật của snapshot đóng băng."""

import json
from collections import Counter
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from sklearn.metrics import precision_recall_curve, roc_curve

ROOT = Path(__file__).resolve().parents[1]
E = ROOT / 'outputs/final_evidence'
results = json.loads((E / 'evaluation/results.json').read_text(encoding='utf-8'))
rows = json.loads((E / 'dataset/manifest_frozen.json').read_text(encoding='utf-8'))
colors = ['#287783', '#42679c', '#ca7736']
plt.rcParams.update({'font.family': 'DejaVu Sans', 'axes.spines.top': False, 'axes.spines.right': False})


def save(fig, name):
    fig.tight_layout()
    fig.savefig(E / 'charts' / (name + '.png'), dpi=155, facecolor='white')
    plt.close(fig)


def horizontal(title, values, name, xlabel):
    fig, ax = plt.subplots(figsize=(7, max(3.5, .3 * len(values))))
    labels, quantities = zip(*values)
    ax.barh(labels, quantities, color=colors[0])
    ax.invert_yaxis()
    ax.set(title=title, xlabel=xlabel)
    save(fig, name)


def main():
    y = results['labels_test']
    models = results['models']
    fig, axes = plt.subplots(1, 3, figsize=(11, 4))
    for ax, (name, entry) in zip(axes, models.items()):
        m = entry['test']
        values = [[m['tn'], m['fp']], [m['fn'], m['tp']]]
        ax.imshow(values, cmap='Blues')
        for a in range(2):
            for b in range(2):
                ax.text(b, a, values[a][b], ha='center', va='center',
                        color='white' if values[a][b] > max(map(max, values)) / 2 else '#173458')
        ax.set(xticks=[0, 1], yticks=[0, 1], xticklabels=['Âm', 'Dương'], yticklabels=['Âm', 'Dương'],
               title=name, xlabel='Dự đoán', ylabel='Nhãn thực nghiệm')
    save(fig, 'confusion_matrices')

    for method, xlabel, ylabel, file in ((roc_curve, 'Tỷ lệ dương giả', 'Tỷ lệ dương thật', 'roc'),
                                         (precision_recall_curve, 'Recall', 'Precision', 'precision_recall')):
        fig, ax = plt.subplots(figsize=(7, 4.7))
        for color, (name, scores) in zip(colors, results['scores_test'].items()):
            a, b, _ = method(y, scores)
            if method is precision_recall_curve:
                a, b = b, a
            metric = models[name]['test']['roc_auc' if method is roc_curve else 'average_precision']
            ax.plot(a, b, label=f'{name} · {metric:.3f}', color=color)
        ax.set(xlabel=xlabel, ylabel=ylabel, title='Final Test theo snapshot đóng băng')
        ax.legend(frameon=False)
        save(fig, file)

    fig, ax = plt.subplots(figsize=(8, 4))
    for i, (name, item) in enumerate(models.items()):
        keys = ['precision', 'recall', 'f1', 'fpr', 'roc_auc', 'average_precision']
        ax.bar([x+(i-1)*.24 for x in range(len(keys))], [item['test'][k] or 0 for k in keys],
               width=.24, color=colors[i], label=name)
    ax.set(xticks=range(len(keys)), xticklabels=['Precision', 'Recall', 'F1', 'FPR', 'ROC-AUC', 'AP'],
           ylim=(0, 1), ylabel='Tỷ lệ', title='So sánh ba cấu hình trên Final Test')
    ax.legend(frameon=False)
    save(fig, 'model_comparison')

    active = results['active']
    model = models[active]
    horizontal('Recall từng kịch bản · ' + active, [(k, m['recall'] or 0) for k, m in model['by_scenario'].items()],
               'scenarios', 'Recall')
    false_alarms = [(k, row['fpr']) for k, row in model['by_label'].items() if row['fpr'] is not None]
    false_alarms += [('social', model['by_benign']['social']['fpr'])] if 'social' in model['by_benign'] else []
    if model['rewrite_control']:
        false_alarms.append(('rewrite-control', model['rewrite_control']['fpr']))
    horizontal('Báo động giả theo nhóm · ' + active, false_alarms, 'false_alarms', 'FPR')
    fig, ax = plt.subplots(figsize=(7, 4))
    scores = results['scores_test'][active]
    for flag, color in enumerate(colors[:2]):
        ax.hist([score for score, target in zip(scores, y) if target == flag], alpha=.62, bins=15, color=color,
                label=['Âm', 'Can thiệp'][flag])
    ax.axvline(model['threshold'], color=colors[2], label='Ngưỡng Validation')
    ax.legend(frameon=False)
    ax.set(xlabel='Điểm bất thường', ylabel='Số ảnh', title='Phân bố điểm trên Final Test')
    save(fig, 'score_distribution')
    time = results['timing']
    batches = time['exiftool_batches']
    stages = time['stages']
    durations = [(key, value*1000) for key, value in stages.items()]
    durations += [('exiftool theo lô', 1000*sum(b['seconds'] for b in batches)/sum(b['images'] for b in batches)),
                  ('Isolation Forest', 1000*time['test_scoring_seconds'][active]/len(y))]
    horizontal('Thời gian trung bình từng công đoạn', durations, 'timing', 'ms / ảnh')
    horizontal('Phân bố nhãn snapshot', list(Counter(row['label'] for row in rows).items()), 'dataset_labels', 'Số ảnh')
    horizontal('Thiết bị ảnh gốc', sorted(Counter(row['device_id'] for row in rows if row['label'] == 'original').items()),
               'dataset_devices', 'Số ảnh nguồn')


if __name__ == '__main__':
    main()

