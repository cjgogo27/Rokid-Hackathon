"""Isolated EHR21 desktop simulator. All manipulation uses joint targets."""
import os
import copy
from pathlib import Path
import xml.etree.ElementTree as ET
import numpy as np
import mujoco as mj
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation


ARM = [f'r_arm_{i}' for i in range(1, 8)]
LIFTED = np.array([.294,-.207,.005,-1.858,-.179,-.001,.012])
LIMITS = np.array([[-3.14,1.88],[-2.88,.087],[-2.30,2.30],[-2.10,-.30],[-1.6,1.6],[-.78,.78],[-1.047,1.047]])


def model_for_station(path, top, layout=None):
    tree = ET.parse(path)
    root = tree.getroot()
    world = root.find('worldbody')
    world.remove(world.find("body[@name='basket']"))
    support = copy.deepcopy(world.find("body[@name='cube']"))
    support.attrib.update(name='support_cube', pos='0.573 -0.145 0.774')
    support.find('freejoint').set('name','support_free')
    support.find('geom').attrib.update(name='support_geom',rgba='0.07 0.26 0.85 1')
    if top == 'blue':
        cube_geom = world.find("body[@name='cube']/geom")
        support_geom = support.find('geom')
        cube_geom.attrib['rgba'], support_geom.attrib['rgba'] = support_geom.attrib['rgba'], cube_geom.attrib['rgba']
    world.append(support)
    if layout is not None:
        for body, (xy, side) in zip((world.find("body[@name='cube']"), support), layout):
            half = float(side)/2
            if not (.52 <= xy[0] <= 1.1 and -.50 <= xy[1] <= .64):
                raise ValueError('实测方块间距超出仿真工作台，请把两块摆近一些。')
            body.set('pos', ' '.join(map(str, [*xy, .740+half+.002])))
            body.find('geom').set('size', ' '.join([str(half)]*3))
    meshdir = (path.parent / root.find('compiler').get('meshdir')).resolve()
    root.find('compiler').set('meshdir', str(meshdir))
    base = root.find(".//body[@name='base_link']")
    for joint in list(base.findall('joint')):
        base.remove(joint)
    for body in [base, *base.iterfind('.//body')]:
        body.set('gravcomp','1')
    # Direct joint-space servo backend, with the motor output force bounds.
    for act in root.findall('actuator/motor'):
        name = act.get('name')
        jname = {'torso_31':'torso_2','torso_33':'torso_3','r_arm_51':'r_arm_6','l_arm_51':'l_arm_6'}.get(name,name)
        joint = root.find(f".//worldbody//joint[@name='{jname}']")
        force = np.fromstring(act.get('ctrlrange'),sep=' ')*float(act.get('gear'))
        kp,kd = (70,2) if 'fg_' in name else (850,35)
        act.tag='position'
        act.attrib.clear()
        act.attrib.update(name=name,joint=jname,kp=str(kp),kv=str(kd),
                          ctrlrange=joint.get('range'),forcerange=' '.join(map(str,force)))
    opt=root.find('option')
    opt.set('integrator','implicitfast')
    root.find('visual/global').attrib.update(offwidth='960',offheight='720')
    root.find('visual/quality').set('shadowsize','1024')
    assets={}
    if os.name=='nt':
        root.find('compiler').set('meshdir','')
        for mesh in root.findall('asset/mesh'):
            source=meshdir / mesh.get('file')
            alias=mesh.get('name')+source.suffix
            assets[alias]=source.read_bytes()
            mesh.set('file',alias)
    return mj.MjModel.from_xml_string(ET.tostring(root,encoding='unicode'),assets=assets)


class Station:
    def __init__(self, path, top, observer=None, layout=None):
        self.m = model_for_station(Path(path), top, layout)
        self.top = top
        self.d = mj.MjData(self.m)
        self.fk = mj.MjData(self.m)
        self.arm = [int(self.m.joint(n).qposadr[0]) for n in ARM]
        self.motors = [self.m.actuator(n if n!='r_arm_6' else 'r_arm_51').id for n in ARM]
        self.grip = self.m.actuator('r_fg_0').id
        self.fingers = [int(self.m.joint(n).qposadr[0]) for n in ('r_fg_0','r_fg_1')]
        self.wrist = self.m.body('r_arm_l7').id
        self.pads=[]
        for name in ('r_fg_l0','r_fg_l1'):
            ids=np.flatnonzero((self.m.geom_bodyid==self.m.body(name).id)&(self.m.geom_contype!=0))
            self.pads.append(min(ids,key=lambda i:self.m.geom_pos[i,2]))
        self.observer=observer
        self.phase='reset'
        self.renderer=None
        mj.mj_forward(self.m,self.d)
        if observer:observer.bind(self)
        self.d.ctrl[self.grip]=.18
        self.step(.3)

    def step(self,duration):
        n=max(1,round(duration/self.m.opt.timestep))
        while n:
            count=1 if self.observer else min(10,n)
            mj.mj_step(self.m,self.d,nstep=count)
            if self.observer:self.observer(self)
            n-=count

    def move(self,q,seconds):
        start=self.d.ctrl[self.motors].copy()
        ticks=max(1,round(seconds/.01))
        for i in range(1,ticks+1):
            t=i/ticks
            self.d.ctrl[self.motors]=start+(q-start)*(t*t*(3-2*t))
            self.step(seconds/ticks)
        self.step(.16)

    def hand(self,angle):
        self.d.ctrl[self.grip]=angle
        self.step(.45)

    def midpoint(self):
        return self.d.geom_xpos[self.pads].mean(axis=0)

    def solve(self,target,angle=.10,direction=(.57,.06,-.82),jaw_axis=(0,1,0),local=False):
        z=-np.asarray(direction,dtype=float);z/=np.linalg.norm(z)
        y=np.asarray(jaw_axis,dtype=float);y=y-(y@z)*z;y/=np.linalg.norm(y)
        desired=np.column_stack([np.cross(y,z),y,z])
        seed=self.d.qpos[self.arm].copy()
        self.copy_robot_feedback()
        self.fk.qpos[self.fingers]=[angle,-angle]
        def residual(q):
            self.fk.qpos[self.arm]=q
            mj.mj_kinematics(self.m,self.fk)
            p=self.fk.geom_xpos[self.pads].mean(axis=0)
            R=self.fk.xmat[self.wrist].reshape(3,3)
            return np.r_[200*(p-target), 1.35*(R-desired).ravel(), .025*(q-seed)]
        candidates=[]
        guesses=(seed,) if local else (seed,[-.6,-.6,.8,-1.4,-.8,.4,.4],[-.8,-.3,-1,-1.4,.9,.4,0])
        for initial in guesses:
            q=least_squares(residual,np.clip(initial,*LIMITS.T),bounds=tuple(LIMITS.T),max_nfev=90).x
            candidates.append((np.linalg.norm(residual(q)),q))
        return min(candidates,key=lambda x:x[0])[1]

    def copy_robot_feedback(self):
        for i in range(self.m.njnt):
            if self.m.jnt_type[i]==mj.mjtJoint.mjJNT_HINGE:
                a=int(self.m.jnt_qposadr[i])
                self.fk.qpos[a]=self.d.qpos[a]

    def transit(self, target, margin=.003):
        """Plan from joint feedback, checking right-arm collision geometry against the calibrated desk."""
        data=self.fk
        self.copy_robot_feedback()
        arm_geoms=[i for i in range(self.m.ngeom) if self.m.geom_contype[i] and self.m.body(self.m.geom_bodyid[i]).name.startswith(('r_arm','r_fg'))]
        table=self.m.geom('table_top').id
        def clear(q):
            data.qpos[self.arm]=q
            mj.mj_kinematics(self.m,data)
            return all(mj.mj_geomDistance(self.m,data,i,table,.04,None)>margin for i in arm_geoms)
        def segment(a,b):
            n=max(1,int(np.ceil(np.max(abs(a-b))/.045)))
            return all(clear(a+(b-a)*t/n) for t in range(1,n+1))
        start=self.d.qpos[self.arm].copy()
        if not clear(target): raise ValueError('Target intersects calibrated table clearance')
        path=[start,target]
        if not segment(start,target):
            rng=np.random.default_rng(531)
            nodes=[start];parents=[-1]
            for k in range(3500):
                sample=target if k%7==0 else rng.uniform(LIMITS[:,0],LIMITS[:,1])
                idx=np.argmin(np.linalg.norm(np.array(nodes)-sample,axis=1))
                delta=sample-nodes[idx]
                cand=nodes[idx]+delta*min(1,.48/max(np.linalg.norm(delta),1e-6))
                if not segment(nodes[idx],cand):continue
                nodes.append(cand);parents.append(idx)
                if not segment(cand,target):continue
                chain=[target];idx=len(nodes)-1
                while idx>=0:
                    chain.append(nodes[idx]);idx=parents[idx]
                path=chain[::-1];break
            else:raise RuntimeError('No clear joint path')
        i=0
        while i<len(path)-1:
            j=len(path)-1
            while j>i+1 and not segment(path[i],path[j]):j-=1
            self.move(path[j],max(.55,np.max(abs(path[j]-path[i]))/.78))
            i=j

    def snapshot(self,camera='head'):
        if self.renderer is None:self.renderer=mj.Renderer(self.m,400,640)
        self.renderer.update_scene(self.d,camera=camera)
        rgb=self.renderer.render().copy()
        self.renderer.enable_depth_rendering()
        depth=self.renderer.render().copy()
        self.renderer.disable_depth_rendering()
        cid=self.m.camera(camera).id
        view=self.renderer.scene.camera[0]
        # Symmetric centered sensor; use rendered frustum to include image scaling.
        f=depth.shape[0]*view.frustum_near/(view.frustum_top-view.frustum_bottom)
        return rgb,depth,(f,self.d.cam_xmat[cid].reshape(3,3).copy(),self.d.cam_xpos[cid].copy())
