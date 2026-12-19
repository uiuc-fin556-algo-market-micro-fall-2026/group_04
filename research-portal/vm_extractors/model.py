from math import log,exp,sqrt,erfc
from bisect import bisect_left

def price(f,k,t,v,sign):
    w=v*sqrt(t)
    d=log(f/k)/w+w/2
    a=-sign/sqrt(2)
    return exp(-.0425*t)*sign*(f*erfc(a*d)-k*erfc(a*(d-w)))/2

def iv(f,k,d,p,side):
    if d<7 or min(f,k,p)<=0 or side!=('P' if k<f else 'C'):return None
    s=1 if side=='C' else -1
    t=d/365
    low,high=0.,5.
    if p>=price(f,k,t,high,s):return None
    for _ in range(28):
        mid=(low+high)/2
        if price(f,k,t,mid,s)>p:high=mid
        else:low=mid
    return (low+high)/2

def smile(points):
    x=sorted(points)
    def interp(r):
        if not x or r<x[0] or r>x[-1]:return None
        if r in points:return points[r]
        j=bisect_left(x,r)
        a,b=x[j-1:j+1]
        return points[a]+(points[b]-points[a])*(r-a)/(b-a)
    return {f'{k:.2f}':round(v,6) if (v:=interp(k)) else None for k in (.90,.95,1.,1.05,1.10)}
