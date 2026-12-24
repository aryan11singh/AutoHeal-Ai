"""Export locally trained model checkpoints and their evaluation metadata."""
from pathlib import Path
import hashlib
import json
import joblib
import sklearn
from app import trained_model
from intelligence import forecast_model

def export(directory=Path('models')):
    directory.mkdir(parents=True,exist_ok=True)
    registry=[]
    for key, trainer in [('isolation_forest',trained_model),('mlp_forecast',forecast_model)]:
        model, report=trainer(); path=directory/f'{key}.joblib'; joblib.dump(model,path,compress=3)
        registry.append({'model_id':key,'version':'4.0.0','file':path.name,'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'scikit_learn_version':sklearn.__version__,'evaluation':report})
    (directory/'registry.json').write_text(json.dumps(registry,indent=2),encoding='utf-8')
    return registry

if __name__=='__main__':
    for entry in export(): print(entry['model_id'],entry['evaluation']['f1'])
