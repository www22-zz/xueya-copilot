import numpy as np, random, time, math, json
rng=np.random.default_rng(42); D=4096; N=518
M_list=[[float(x) for x in rng.standard_normal(D)] for _ in range(N)]
for v in M_list:
 n=math.sqrt(sum(x*x for x in v)); v[:]=[x/n for x in v]
q=[float(x) for x in rng.standard_normal(D)]; qn=math.sqrt(sum(x*x for x in q)); q=[x/qn for x in q]
t=time.perf_counter(); list_scores=[sum(a*b for a,b in zip(q,v)) for v in M_list]; list_ms=(time.perf_counter()-t)*1000
t=time.perf_counter(); M64=np.asarray(M_list,dtype=np.float64); build64=(time.perf_counter()-t)*1000
t=time.perf_counter(); s64=M64 @ np.asarray(q,dtype=np.float64); mat64_ms=(time.perf_counter()-t)*1000
t=time.perf_counter(); M32=np.asarray(M_list,dtype=np.float32); build32=(time.perf_counter()-t)*1000
t=time.perf_counter(); s32=M32 @ np.asarray(q,dtype=np.float32); mat32_ms=(time.perf_counter()-t)*1000
o_list=sorted(range(N),key=lambda i:(-list_scores[i],i)); o64=sorted(range(N),key=lambda i:(-float(s64[i]),i)); o32=sorted(range(N),key=lambda i:(-float(s32[i]),i))
print(json.dumps({'numpy':np.__version__,'list_exact_ms':round(list_ms,2),'build_f64_ms':round(build64,2),'matvec_f64_ms':round(mat64_ms,2),'build_f32_ms':round(build32,2),'matvec_f32_ms':round(mat32_ms,2),'order_f64_same':o64==o_list,'order_f32_same':o32==o_list,'max_abs_diff_f64':float(max(abs(a-float(b)) for a,b in zip(list_scores,s64))),'max_abs_diff_f32':float(max(abs(a-float(b)) for a,b in zip(list_scores,s32))),'bytes_f64':int(M64.nbytes),'bytes_f32':int(M32.nbytes)}))
