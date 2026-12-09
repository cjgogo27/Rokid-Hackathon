"""Read-only physics acceptance and recording, separate from the agent sensors."""
import csv
import os
import shutil
import json
import subprocess
from pathlib import Path
import numpy as np
import mujoco as mj
from PIL import Image,ImageDraw


class Audit:
    def __init__(self,out,on_frame=None,on_live_frame=None):
        self.on_frame=on_frame
        self.on_live_frame=on_live_frame
        self.frame_count=0
        self.replay=[]
        self.out=Path(out)
        self.table_hits=0
        self.trace=[]
        self.next_sample=0
        self.next_frame=0
        self.frames=[]
        self.renderer=None
        self.video=None
        self.samples={}
        self.support_since=None

    def bind(self,s):
        m=s.m
        self.cube=m.geom('cube_geom').id
        self.table=m.geom('table_top').id
        self.bottom=m.geom('support_geom').id
        self.robot={i for i in range(m.ngeom) if m.geom_contype[i] and m.body(m.geom_bodyid[i]).name.startswith(('r_','l_','torso','neck','base_link'))}
        self.fingers=[{i for i in range(m.ngeom) if m.geom_contype[i] and m.geom_bodyid[i]==m.body(n).id} for n in ('r_fg_l0','r_fg_l1')]
        self.hand=set.union(*self.fingers)
        self.renderer=mj.Renderer(m,400,640)
        self.cam=mj.MjvCamera()
        self.cam.type=mj.mjtCamera.mjCAMERA_FREE
        self.cam.lookat[:]=[.32,-.09,.93]
        self.cam.distance=1.62
        self.cam.azimuth=135
        self.cam.elevation=-19
        encoder=os.environ.get('STACK_FFMPEG') or shutil.which('ffmpeg')
        if not encoder:
            import imageio_ffmpeg
            encoder=imageio_ffmpeg.get_ffmpeg_exe()
        self.video=subprocess.Popen([encoder,'-hide_banner','-loglevel','error','-f','rawvideo','-pixel_format','rgb24',
            '-video_size','640x400','-framerate','20','-i','-','-an','-c:v','libx264','-pix_fmt','yuv420p',
            '-crf','19','-movflags','+faststart',str(self.out/'run.mp4')],stdin=subprocess.PIPE)

    def __call__(self,s):
        d=s.d
        contacts=[tuple(c.geom) for c in d.contact if c.dist<=0]
        others={b if a==self.cube else a for a,b in contacts if self.cube in (a,b)}
        blue_neighbors={b if a==self.bottom else a for a,b in contacts if self.bottom in (a,b)}
        supported=self.bottom in others and self.table in blue_neighbors and self.table not in others and not self.robot.intersection(others|blue_neighbors)
        if supported and self.support_since is None:self.support_since=float(d.time)
        if not supported:self.support_since=None
        for a,b in contacts:
            if (a==self.table and b in self.robot) or (b==self.table and a in self.robot):
                self.table_hits+=1
        if d.time>=self.next_sample:
            self.next_sample=d.time+.0199
            p=d.geom_xpos[self.cube]
            self.trace.append([float(d.time),s.phase,*map(float,p),bool(self.fingers[0]&others),bool(self.fingers[1]&others),
                               self.bottom in others,self.table in others,self.table_hits,
                               *map(float,d.geom_xpos[self.bottom]),self.table in blue_neighbors])
        if d.time>=self.next_frame:
            self.next_frame+=.05
            self.renderer.update_scene(d,camera=self.cam)
            frame=Image.fromarray(self.renderer.render())
            draw=ImageDraw.Draw(frame)
            draw.rectangle((0,0,640,22),fill=(28,35,43))
            draw.text((10,4),f'EHR21G   |   {s.phase.upper()}   |   {d.time:.2f} s',fill='white')
            self.video.stdin.write(frame.tobytes())
            if self.on_live_frame:
                self.on_live_frame(s.phase,frame)
            if self.frame_count % 5 == 0:
                small=frame.resize((272,170),Image.Resampling.LANCZOS)
                self.replay.append(small)
                if self.on_frame:self.on_frame(s.phase,small)
            self.frame_count+=1
            if s.phase in ('observe','lift','carry','settle'):self.samples[s.phase]=frame.copy()

    def result(self,s,finalize=True,display_stack=False):
        d,m=s.d,s.m
        if finalize and self.video:
            self.video.stdin.close()
            if self.video.wait()!=0:raise RuntimeError('Video encoder failed')
            self.video=None
        if finalize:
            if self.renderer:self.renderer.close()
            with (self.out/'physics.csv').open('w',newline='') as f:
                writer=csv.writer(f)
                writer.writerow(['time_s','stage','top_x','top_y','top_z','finger_a','finger_b','top_base_contact','top_table_contact','robot_table_contact_count','base_x','base_y','base_z','base_table_contact'])
                writer.writerows(self.trace)
        starts=[r for r in self.trace if r[1]=='observe' and r[8]]
        ref=starts[-1][4] if starts else self.trace[0][4]
        free_lift=[r for r in self.trace if r[1] in ('lift','carry') and r[5] and r[6] and not r[7] and not r[8]]
        height=max((r[4]-ref for r in free_lift),default=0)
        window=[r for r in self.trace if r[0]>=d.time-1.]
        speed=max(float(np.linalg.norm(d.joint(joint).qvel[:3])) for joint in ('cube_free','support_free'))
        delta=d.geom_xpos[self.cube]-d.geom_xpos[self.bottom]
        side=float(2*m.geom_size[self.cube,2])
        xy=float(np.linalg.norm(delta[:2]))
        support_time=float(d.time-self.support_since) if self.support_since is not None else 0.
        hand_dist=min(mj.mj_geomDistance(m,d,i,self.cube,2.,None) for i in self.hand)
        drift=max(float(np.ptp([r[i:i+3] for r in window],axis=0).max()) for i in (2,10))
        stack_height=(side/2)+m.geom_size[self.bottom,2]
        # Display mode also accepts a stable, slightly off-centre real placement.
        xy_limit=min(.022,.44*side) if display_stack else min(.018,.36*side)
        supported=support_time>=1 and abs(delta[2]-stack_height)<.004 and xy<xy_limit
        result=dict(success=bool(starts and height>min(.035,stack_height*.65) and supported and drift<.002 and speed<.01 and hand_dist>.06 and not self.table_hits),
                    lift_with_bilateral_contact_m=float(height), robot_table_contact_count=self.table_hits,
                    final_center_xy_offset_m=xy,final_center_height_difference_m=float(delta[2]),
                    continuous_stack_contact_after_release_s=support_time,cube_side_m=side,
                    final_hand_surface_distance_m=float(hand_dist),max_axis_drift_last_second_m=drift,
                    final_linear_speed_m_s=speed,initial_cube_center_z_m=ref,final_top_center_m=d.geom_xpos[self.cube].tolist(),
                    final_base_center_m=d.geom_xpos[self.bottom].tolist(),
                    simulation_time_s=d.time,model_backend='fixed-base gravity-compensated joint position servo; original collision geometry')
        if finalize:
            (self.out/'verification.json').write_text(json.dumps(result,indent=2))
            for name,frame in self.samples.items():frame.save(self.out/(name+'.png'))
        return result
