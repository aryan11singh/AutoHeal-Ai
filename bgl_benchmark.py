"""Reproducible alert classification benchmark on privacy-minimized LogHub BGL counts."""
import json
from pathlib import Path

from sklearn.feature_extraction import DictVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import confusion_matrix, precision_recall_fscore_support

ROOT = Path(__file__).resolve().parent


def evaluate(dataset):
    records = json.loads(Path(dataset).read_text(encoding='utf-8-sig'))
    data = {'train': ([], []), 'test': ([], [])}
    for split, kind, component, level, alert, count in records['groups']:
        x, y = data[split]
        x.extend([{'type': kind, 'component': component, 'level': level}] * count)
        y.extend([alert] * count)
    X, y = data['train']
    test_x, test_y = data['test']
    assert len(X) == 1400 and len(test_x) == 600 and set(y) == set(test_y) == {0, 1}
    vector = DictVectorizer()
    model = LogisticRegression(class_weight='balanced', max_iter=1000, random_state=24)
    model.fit(vector.fit_transform(X), y)

    def metrics(pred):
        p, r, f, _ = precision_recall_fscore_support(test_y, pred, average='binary', zero_division=0)
        return {'precision': round(float(p), 4), 'recall': round(float(r), 4), 'f1': round(float(f), 4),
                'confusion_matrix': confusion_matrix(test_y, pred, labels=[0, 1]).tolist()}

    return {'source': records['source'], 'source_git_blob_sha': records['source_git_blob_sha'],
            'task': 'Same-record alert detection, not prediction of future outages',
            'split': records['split'], 'training_samples': len(X), 'test_samples': len(test_x),
            'training_alerts': sum(y), 'test_alerts': sum(test_y),
            'features': list(vector.get_feature_names_out()),
            'model': 'Class-balanced Logistic Regression',
            'model_metrics': metrics(model.predict(vector.transform(test_x))),
            'severity_baseline': metrics([int(row['level'] != 'INFO') for row in test_x]),
            'coefficients': dict(zip(vector.get_feature_names_out(), map(float, model.coef_[0]))),
            'intercept': float(model.intercept_[0]),
            'limitations': 'A small historical research sample. Log severity is a strong proxy for the alert label; this is not independent fault causality, calibrated risk, or representative production accuracy. Raw message text, node identifiers and timestamps are not published.'}


if __name__ == '__main__':
    report = evaluate(ROOT/'datasets/bgl_alert_counts.json')
    path = ROOT/'models/bgl_alert_report.json'
    path.write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps(report, indent=2))
