"""Publish synthetic model evaluation and trusted exports to MLflow on request."""
import argparse
import hashlib
import json
from pathlib import Path

def validated_registry(directory):
    entries=json.loads((directory/'registry.json').read_text(encoding='utf-8'))
    for item in entries:
        filename=item['file']
        if Path(filename).name != filename: raise ValueError('Unsafe artifact filename.')
        if hashlib.sha256((directory/filename).read_bytes()).hexdigest()!=item['sha256']:
            raise ValueError(f'Artifact hash mismatch: {filename}')
    return entries

def publish(directory,tracking_uri):
    import mlflow
    entries=validated_registry(directory)
    mlflow.set_tracking_uri(tracking_uri)
    mlflow.set_experiment('AutoHeal AI Synthetic Benchmarks')
    for item in entries:
        evaluation=item['evaluation']
        with mlflow.start_run(run_name=item['model_id']+'-'+item['version']):
            mlflow.log_params({'training_samples':evaluation['training_samples'],'test_samples':evaluation['test_samples'],'scikit_learn_version':item['scikit_learn_version']})
            mlflow.log_metrics({k:evaluation[k] for k in ('precision','recall','f1')})
            mlflow.set_tags({'dataset':'synthetic','model_sha256':item['sha256'],'release':item['version']})
            mlflow.log_artifact(str(directory/item['file']),artifact_path='model-checkpoint')
            mlflow.log_artifact(str(directory/'registry.json'),artifact_path='metadata')

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__); parser.add_argument('--tracking-uri',required=True); parser.add_argument('--models',type=Path,default=Path('models')); args=parser.parse_args()
    publish(args.models,args.tracking_uri)
