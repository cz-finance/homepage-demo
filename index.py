"""本地稠密 LSA 向量和独立 BM25 倒排索引，运行时只用 NumPy。"""
import os
for key in ["OPENBLAS_NUM_THREADS","MKL_NUM_THREADS","OMP_NUM_THREADS"]:
    os.environ.setdefault(key,"2")
from collections import Counter, defaultdict
from pathlib import Path
import math, time, re, json
import numpy as np

ROOT=Path(__file__).resolve().parent
DATA=ROOT/"data"
DIM=128
def terms(s):
    for part in re.findall(r"[\u4e00-\u9fff]+|[a-zA-Z]+|20[12]\d年?",s.lower()):
        if part[0].isascii():
            yield part
        else:
            yield from (part[i:i+2] for i in range(len(part)-1))

def read_chunks():
    with (DATA/"chunks.jsonl").open(encoding="utf8") as file:
        return [json.loads(line) for line in file]

def unit(x):
    return x/np.maximum(np.linalg.norm(x,axis=-1,keepdims=True),1e-9)

def sparse_mul(row,col,val,n,mat):
    """按行排列的稀疏矩阵乘法。按非零项分批，避免创建完整词项矩阵。"""
    edges=np.r_[0,np.flatnonzero(row[1:]!=row[:-1])+1,len(row)]
    out=np.zeros((n,mat.shape[1]),dtype="f")
    for i in range(0,len(edges)-1,256):
        loc=edges[i:i+257]
        a,b=loc[0],loc[-1]
        out[row[loc[:-1]]]=np.add.reduceat(mat[col[a:b]]*val[a:b,None],loc[:-1]-a,axis=0)
    return out

def lsa(r,c,w,n,m):
    order=c.argsort(kind="stable")
    def forward(x): return sparse_mul(r,c,w,n,x)
    def transpose(x): return sparse_mul(c[order],r[order],w[order],m,x)
    def qr(x): return np.linalg.qr(x,mode="reduced")[0]
    # 随机化截断 SVD。固定随机种子，过采样 16，两次幂迭代。
    q=qr(forward(np.random.default_rng(17).standard_normal((m,DIM+16),dtype="f")))
    for _ in range(2):
        q=qr(forward(qr(transpose(q))))
    b=transpose(q)
    eig,U=np.linalg.eigh(b.T@b)
    V=(b@U[:,-DIM:])/np.sqrt(np.maximum(eig[-DIM:],1e-8))
    return V,unit(forward(V))

def build():
    t=time.perf_counter()
    docs=read_chunks()
    n=len(docs)
    counts=[Counter(terms(d["text"])) for d in docs]
    freq=Counter(k for row in counts for k in row)
    vocab={k:i for i,k in enumerate(sorted(k for k,v in freq.items() if v>=3))}
    dl=np.array([sum(row.values()) for row in counts],dtype="f")
    lengths=1.5*(.25+.75*dl/max(1,dl.mean()))
    bm=defaultdict(list)
    rows,cols,vals=[],[],[]
    idf=np.array([math.log((n+1)/(freq[k]+1))+1 for k in vocab],dtype="f")
    for i,row in enumerate(counts):
        for k,f in row.items():
            score=math.log(1+(n-freq[k]+.5)/(freq[k]+.5))*2.5*f/(f+float(lengths[i]))
            bm[k].append((i,round(score,6)))
            if k in vocab:
                rows.append(i); cols.append(vocab[k]); vals.append((1+math.log(f))*idf[vocab[k]])
    r,c,w=np.array(rows),np.array(cols),np.array(vals,dtype="f")
    w/=np.sqrt(np.bincount(r,weights=w*w)[r])
    V,emb=lsa(r,c,w,n,len(vocab))
    assert emb.shape==(n,DIM) and np.isfinite(emb).all()
    np.savez(DATA/"vectors.npz",idf=idf,projection=V,emb=emb)
    (DATA/"postings.json").write_text(json.dumps([vocab,bm],ensure_ascii=False,separators=(",",":")),"utf8")
    print(f"{n} 块，向量 {emb.shape}，向量词项 {len(vocab)}，BM25 词项 {len(bm)}，用时 {time.perf_counter()-t:.2f} 秒")

class Index:
    def __init__(self):
        self.docs=read_chunks()
        with np.load(DATA/"vectors.npz",allow_pickle=False) as a:
            self.emb,self.V,self.idf=a["emb"],a["projection"],a["idf"]
        self.vocab,postings=json.loads((DATA/"postings.json").read_text("utf8"))
        self.bm={k:(np.array([i for i,s in v]),np.array([s for i,s in v])) for k,v in postings.items()}
        self.groups=defaultdict(list)
        for i,d in enumerate(self.docs): self.groups[d["code"]].append(i)
        assert len(self.docs)==len(self.emb)

    def score(self,q):
        bm=np.zeros(len(self.docs),dtype="f")
        v=np.zeros(self.V.shape[1],dtype="f")
        for k,f in Counter(terms(q)).items():
            if k in self.bm:
                ix,sc=self.bm[k]
                bm[ix]+=sc
            if k in self.vocab:
                j=self.vocab[k]
                v+=self.V[j]*self.idf[j]*(1+math.log(f))
        return bm,self.emb@unit(v)

if __name__=="__main__": build()
