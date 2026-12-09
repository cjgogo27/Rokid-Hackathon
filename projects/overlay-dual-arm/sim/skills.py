import numpy as np
from vision import locate


class Skills:
    def __init__(self,station):
        self.s=station
        self.objects={}
        self.history=[]
        self.s.phase='observe'
        self.s.d.ctrl[self.s.m.actuator('neck_2').id]=.43
        self.s.step(.8)
        self.objects=locate(self.s.snapshot(), self.s.top)
        if set(self.objects)!={'cube','support'}:raise ValueError(f'Incomplete RGB-D detections: {sorted(self.objects)}')

    def invoke(self,action):
        s=self.s
        if action=='approach' and self.history:
            s.hand(.18)
            detected=locate(s.snapshot(), s.top)
            if 'cube' not in detected:raise ValueError('Cube is occluded; reset view before approaching')
            self.objects.update(detected)
        pick=self.objects['cube']-[0,0,.009]
        support=self.objects['support']
        drop=support+[0,0,.112]
        def reach(p):s.transit(s.solve(p))
        s.phase=action
        if action=='approach':reach(pick+[0,0,.11])
        elif action=='pinch':
            reach(pick)
            s.hand(.032)
        elif action=='lift':reach(pick+[0,0,.14])
        elif action=='carry':reach(drop)
        elif action=='place':
            # Estimate the carried cube's offset in the fingers from its visible upper surface.
            measured=locate(s.snapshot(), s.top)
            if 'cube' not in measured:raise ValueError('Carried cube occluded during alignment')
            displacement=support+[0,0,.052]-measured['cube']
            reach(s.midpoint()+displacement)
            start=float(s.d.ctrl[s.grip])
            for u in np.linspace(0,1,40):
                s.d.ctrl[s.grip]=start+(.21-start)*u*u*(3-2*u)
                s.step(.80/40)
            s.step(.35)
        elif action=='withdraw':
            reach(s.midpoint()+[0,0,.08])
            reach(support+[-.065,-.04,.17])
        else:raise ValueError('Unknown skill')
        self.history.append(action)
