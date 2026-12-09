"""Pixel and depth observations from the calibrated head camera."""
import numpy as np
from scipy import ndimage

def locate(snapshot, top):
    rgb,depth,(f,R,origin)=snapshot
    h,w=depth.shape
    v,u=np.mgrid[:h,:w]
    cloud=np.stack(((u+.5-w/2)*depth/f,(h/2-v-.5)*depth/f,-depth),axis=2)@R.T+origin
    red,green,blue=rgb.astype(float).transpose(2,0,1)
    nearby=(depth>.1)&(depth<1.4)
    yellow=(red>75)&(red>blue*1.6)&(green>blue*1.45)&nearby
    support=(blue>70)&(blue>2*red)&(blue>1.45*green)&nearby
    result={}
    for name,mask in [('cube',yellow),('support',support)]:
        labels,count=ndimage.label(mask)
        if not count:continue
        largest=np.bincount(labels.ravel())[1:].argmax()+1
        points=cloud[labels==largest]
        if len(points)<18:continue
        z=np.percentile(points[:,2],96)
        surface=points[points[:,2]>z-.006]
        if len(surface)<10:continue
        xy=(np.percentile(surface[:,:2],2,axis=0)+np.percentile(surface[:,:2],98,axis=0))/2
        result[name]=np.r_[xy,z]
    if top == 'blue':
        return {('support' if key == 'cube' else 'cube'): value for key, value in result.items()}
    return result
