from pathlib import Path
import os
from urllib.parse import urlparse
import sys
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
env={}
f=ROOT/'.env'
if f.exists():
    for line in f.read_text(encoding='utf-8-sig').splitlines():
        if '=' in line and not line.lstrip().startswith('#'):
            k,v=line.split('=',1); env.setdefault(k.strip(), v.strip().strip('\"\''))
def host(url):
    u=urlparse(url or '')
    return (u.scheme+'://'+u.hostname+u.path) if u.hostname else (url or '')
def state(key):
    v=env.get(key,'')
    return 'configured' if v and v!='replace_with_your_key' else 'not_configured'
print('=== text/llm (backend.xueya.config.load_config) ===')
from backend.xueya.config import load_config
c=load_config()
print('model:',c.model)
print('api_key:', 'configured' if c.api_key else 'not_configured')
print('base_url:',host(c.base_url))
print('session_id_configured:', bool(c.session_id))
print('rag_general_fallback:',c.rag_general_fallback)
print('rag_general_fallback_env:',env.get('AI_RAG_GENERAL_FALLBACK'))
print('api_slots:',c.api_slots)
print('run_timeout:',c.run_timeout)
print('answer_output_tokens:',c.answer_output_tokens,'max_output_tokens:',c.max_output_tokens)
print('thinking_capability_env:',env.get('AI_THINKING_CAPABILITY',''))
print('audio:',{'base':host(c.audio_base_url),'key':'configured' if c.audio_api_key else 'not_configured','model':c.audio_model,'asr_model':c.asr_model})
print('image:',{'base':host(c.image_base_url),'key':'configured' if c.image_api_key else 'not_configured','model':c.image_model})
print('=== RAG provider groups (from .env keys only; values masked) ===')
print('RAG_EMBEDDING:',{'provider':env.get('RAG_EMBEDDING_PROVIDER',''),'model':env.get('RAG_EMBEDDING_MODEL',''),'base':host(env.get('RAG_EMBEDDING_BASE_URL','')),'dimension':env.get('RAG_EMBEDDING_DIMENSION',''),'revision':env.get('RAG_EMBEDDING_REVISION',''),'timeout':env.get('RAG_EMBEDDING_TIMEOUT_SECONDS',''),'key':state('RAG_EMBEDDING_API_KEY')})
print('RAG_RERANK:',{'provider':env.get('RAG_RERANK_PROVIDER',''),'model':env.get('RAG_RERANK_MODEL',''),'base':host(env.get('RAG_RERANK_BASE_URL','')),'key':state('RAG_RERANK_API_KEY')})
print('RAG_OCR:',{'provider':env.get('RAG_OCR_PROVIDER',''),'model':env.get('RAG_OCR_MODEL',''),'base':host(env.get('RAG_OCR_BASE_URL','')),'timeout':env.get('RAG_OCR_TIMEOUT_SECONDS',''),'key':state('RAG_OCR_API_KEY')})
print('shared_embedding:',{'flag':env.get('XUEYA_SHARED_EMBEDDING','(default 1)'),'team_file_exists':(ROOT/'.env.team-embedding').exists(),'team_key':'configured' if state('RAG_EMBEDDING_API_KEY')=='not_configured' and (ROOT/'.env.team-embedding').exists() and 'KEY=' in (ROOT/'.env.team-embedding').read_text(encoding='utf-8',errors='ignore') else 'see_main_or_absent'})
print('TAVILY_API_KEY:',state('TAVILY_API_KEY'))
print('XUEYA_CATALOG_ENABLED:',env.get('XUEYA_CATALOG_ENABLED',''))
print('AI_RUN_MAX_MODEL_CALLS:',env.get('AI_RUN_MAX_MODEL_CALLS',''))
print('env_override_presence:',{k:(k in os.environ) for k in ['DEEPSEEK_API_KEY','DEEPSEEK_BASE_URL','DEEPSEEK_MODEL','RAG_EMBEDDING_API_KEY','RAG_RERANK_API_KEY','RAG_OCR_API_KEY','TAVILY_API_KEY']})