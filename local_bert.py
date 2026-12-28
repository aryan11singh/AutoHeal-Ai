"""Minimal BERT encoder for AutoHeal's fixed, local event-classification checkpoints.

Uses only PyTorch and safetensors. No model hub, dynamic code, pickle, tokenizer,
or generic pretrained model loader. Supports the two-layer architecture used here.
"""
from dataclasses import dataclass, asdict
from pathlib import Path
from types import SimpleNamespace
import json
import math
import torch
from torch import nn
from torch.nn import functional as F
from safetensors.torch import load_file, save_file

@dataclass(frozen=True)
class BertConfig:
    vocab_size:int
    hidden_size:int=48
    num_hidden_layers:int=2
    num_attention_heads:int=4
    intermediate_size:int=96
    max_position_embeddings:int=64
    pad_token_id:int=0
    num_labels:int=2
    layer_norm_eps:float=1e-12
    hidden_dropout_prob:float=.1
    attention_probs_dropout_prob:float=.1
    initializer_range:float=.02
    type_vocab_size:int=2
    def __post_init__(self):
        if (self.hidden_size,self.num_hidden_layers,self.num_attention_heads,self.intermediate_size,self.pad_token_id,self.num_labels,self.type_vocab_size)!=(48,2,4,96,0,2,2) or not 4<=self.vocab_size<=1024 or self.max_position_embeddings not in (64,128):
            raise ValueError('Unsupported AutoHeal BERT architecture.')
        if (self.layer_norm_eps,self.hidden_dropout_prob,self.attention_probs_dropout_prob,self.initializer_range)!=(1e-12,.1,.1,.02):raise ValueError('Unsupported encoder settings.')

class Embeddings(nn.Module):
    def __init__(self,c):
        super().__init__();self.word_embeddings=nn.Embedding(c.vocab_size,c.hidden_size,padding_idx=0);self.position_embeddings=nn.Embedding(c.max_position_embeddings,c.hidden_size);self.token_type_embeddings=nn.Embedding(2,c.hidden_size);self.LayerNorm=nn.LayerNorm(c.hidden_size,eps=c.layer_norm_eps);self.dropout=nn.Dropout(c.hidden_dropout_prob)
    def forward(self,x):
        pos=torch.arange(x.shape[1],device=x.device).unsqueeze(0)
        return self.dropout(self.LayerNorm(self.word_embeddings(x)+self.token_type_embeddings(torch.zeros_like(x))+self.position_embeddings(pos)))

class SelfAttention(nn.Module):
    def __init__(self,c):
        super().__init__();self.query=nn.Linear(c.hidden_size,c.hidden_size);self.key=nn.Linear(c.hidden_size,c.hidden_size);self.value=nn.Linear(c.hidden_size,c.hidden_size);self.heads=c.num_attention_heads;self.dropout=c.attention_probs_dropout_prob
    def forward(self,x,mask):
        def split(t):return t.reshape(t.shape[0],t.shape[1],self.heads,t.shape[2]//self.heads).transpose(1,2)
        q,k,v=(split(proj(x)) for proj in (self.query,self.key,self.value))
        scores=(q@k.transpose(-1,-2))/math.sqrt(q.shape[-1]);scores=scores.masked_fill(~mask[:,None,None,:],torch.finfo(scores.dtype).min)
        weights=F.dropout(torch.softmax(scores,dim=-1),p=self.dropout,training=self.training)
        return (weights@v).transpose(1,2).contiguous().reshape_as(x)

class ResidualOutput(nn.Module):
    def __init__(self,c,input_size):
        super().__init__();self.dense=nn.Linear(input_size,c.hidden_size);self.LayerNorm=nn.LayerNorm(c.hidden_size,eps=c.layer_norm_eps);self.dropout=nn.Dropout(c.hidden_dropout_prob)
    def forward(self,x,residual):return self.LayerNorm(self.dropout(self.dense(x))+residual)

class Attention(nn.Module):
    def __init__(self,c):
        super().__init__();self.add_module('self',SelfAttention(c));self.output=ResidualOutput(c,c.hidden_size)
    def forward(self,x,mask):return self.output(self._modules['self'](x,mask),x)

class Intermediate(nn.Module):
    def __init__(self,c):super().__init__();self.dense=nn.Linear(c.hidden_size,c.intermediate_size)
    def forward(self,x):return F.gelu(self.dense(x))

class Layer(nn.Module):
    def __init__(self,c):
        super().__init__();self.attention=Attention(c);self.intermediate=Intermediate(c);self.output=ResidualOutput(c,c.intermediate_size)
    def forward(self,x,mask):
        x=self.attention(x,mask);return self.output(self.intermediate(x),x)

class Encoder(nn.Module):
    def __init__(self,c):super().__init__();self.layer=nn.ModuleList(Layer(c) for _ in range(c.num_hidden_layers))
    def forward(self,x,mask):
        for layer in self.layer:x=layer(x,mask)
        return x

class Pooler(nn.Module):
    def __init__(self,c):super().__init__();self.dense=nn.Linear(c.hidden_size,c.hidden_size)
    def forward(self,x):return torch.tanh(self.dense(x[:,0]))

class Bert(nn.Module):
    def __init__(self,c):super().__init__();self.embeddings=Embeddings(c);self.encoder=Encoder(c);self.pooler=Pooler(c)
    def forward(self,x,mask):return self.pooler(self.encoder(self.embeddings(x),mask))

class BertForSequenceClassification(nn.Module):
    def __init__(self,config):
        super().__init__();self.config=config;self.bert=Bert(config);self.dropout=nn.Dropout(config.hidden_dropout_prob);self.classifier=nn.Linear(config.hidden_size,config.num_labels);self.apply(self._init)
    def _init(self,module):
        if isinstance(module,(nn.Linear,nn.Embedding)):
            nn.init.normal_(module.weight,mean=0,std=self.config.initializer_range)
            if isinstance(module,nn.Linear):nn.init.zeros_(module.bias)
            if isinstance(module,nn.Embedding) and module.padding_idx is not None:
                with torch.no_grad():module.weight[module.padding_idx].zero_()
        elif isinstance(module,nn.LayerNorm):nn.init.ones_(module.weight);nn.init.zeros_(module.bias)
    def forward(self,input_ids,attention_mask):
        if input_ids.ndim!=2 or input_ids.shape!=attention_mask.shape or not 1<=input_ids.shape[1]<=self.config.max_position_embeddings:raise ValueError('Invalid BERT input shape.')
        return SimpleNamespace(logits=self.classifier(self.dropout(self.bert(input_ids,attention_mask.bool()))))
    @classmethod
    def from_pretrained(cls,root,*,local_files_only=True,use_safetensors=True):
        if not local_files_only or not use_safetensors:raise ValueError('Only local safetensors supported.')
        root=Path(root);raw=json.loads((root/'config.json').read_text(encoding='utf-8'))
        if raw.get('model_type')!='bert' or raw.get('hidden_act','gelu')!='gelu' or raw.get('position_embedding_type','absolute')!='absolute':raise ValueError('Unexpected checkpoint architecture.')
        c=BertConfig(**{k:v for k,v in raw.items() if k in BertConfig.__dataclass_fields__});m=cls(c);m.load_state_dict(load_file(root/'model.safetensors',device='cpu'),strict=True);return m.eval()
    def save_pretrained(self,root,*,safe_serialization=True):
        if not safe_serialization:raise ValueError('Only safetensors are supported.')
        root=Path(root);root.mkdir(parents=True,exist_ok=True);config={**asdict(self.config),'model_type':'bert','hidden_act':'gelu','position_embedding_type':'absolute','architectures':['BertForSequenceClassification']};(root/'config.json').write_text(json.dumps(config,indent=2),encoding='utf-8');save_file({k:v.detach().cpu().contiguous() for k,v in self.state_dict().items()},root/'model.safetensors')
