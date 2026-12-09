"""Replay measured translations at their recorded times using the right gripper."""
import csv
import numpy as np
from scipy.spatial.transform import Rotation


class RecordedPath:
    def __init__(self, record):
        self.tag = int(record['top_id'])
        base = 81-self.tag
        idx = self.tag-40
        origin, support = np.array(record['initial'])[[idx,1-idx]]
        sides = {int(k):v for k,v in record['sides_m'].items()}
        # Rigid tabletop registration: pick at the known reachable station anchor,
        # and rotate the pick-to-base direction onto the robot's working diagonal.
        v = support[:2]-origin[:2]
        yaw = np.arctan2(.135,.048)-np.arctan2(v[1],v[0])
        self.axes = Rotation.from_euler('z',yaw).as_matrix()
        anchor = np.array([.525,-.280,.740+sides[self.tag]/2])
        self.translation = anchor-self.axes@origin
        self.layout=[(anchor[:2],sides[self.tag]),((self.axes@support+self.translation)[:2],sides[base])]
        ts, points = [], []
        for f in record['frames']:
            poses = {int(k):v for k,v in f['poses'].items()}
            if self.tag in poses:
                ts.append(f['t'])
                points.append(self.axes@poses[self.tag]['center']+self.translation)
        self.times = np.asarray(ts)
        self.xyz = np.asarray(points)
        active = np.flatnonzero(np.linalg.norm(self.xyz-anchor,axis=1)>.010)
        if not len(active) or len(ts)<5:
            raise ValueError('有效轨迹点不足，请放慢演示。')
        start=max(0,active[0]-1)
        self.times=self.times[start:]-self.times[start]
        self.xyz=self.xyz[start:]
        if self.times[-1]>50:
            raise ValueError('搬运时间超过 50 秒，请缩短本次示范。')
        if np.max(np.diff(self.times))>1.60:
            raise ValueError('轨迹缺失时间过长，请重新示范。')
        self.duration=float(self.times[-1])

    def at(self,t):
        return np.array([np.interp(t,self.times,a) for a in self.xyz.T])

    def run(self,s,out):
        obj=s.m.geom('cube_geom').id
        def position():
            return s.d.geom_xpos[obj].copy()
        rows=[]
        def sample(t):
            target=self.at(t)
            actual=position()
            rows.append([t,*target,*actual,float(np.linalg.norm(target-actual))])
        sample(0.)
        steps=max(1,int(np.ceil(self.duration/.15)))
        for i in range(1,steps+1):
            t=i*self.duration/steps
            target=self.at(t)
            correction=target-position()
            if np.linalg.norm(correction)>.095:
                raise ValueError('轨迹太快或超出工作空间，请放慢演示或缩小绕行幅度。')
            q=s.solve(s.midpoint()+correction,angle=float(s.d.qpos[s.fingers[0]]),local=True)
            start=s.d.ctrl[s.motors].copy()
            dt=self.duration/steps
            ticks=max(1,round(dt/.01))
            for n in range(1,ticks+1):
                s.d.ctrl[s.motors]=start+(q-start)*(n/ticks)
                s.step(dt/ticks)
            sample(t)
        with (out/'trajectory-comparison.csv').open('w',newline='') as f:
            w=csv.writer(f)
            w.writerow(['demo_time_s','target_x_m','target_y_m','target_z_m','actual_x_m','actual_y_m','actual_z_m','error_m'])
            w.writerows(rows)
        errors=np.array(rows)[:,-1]
        return dict(tag=self.tag,duration_s=self.duration,valid_samples=len(self.times),
                    rms_m=float(np.sqrt(np.mean(errors**2))),p95_m=float(np.percentile(errors,95)),
                    max_m=float(errors.max()),board_to_sim_R=self.axes.tolist(),
                    board_to_sim_translation_m=self.translation.tolist())
