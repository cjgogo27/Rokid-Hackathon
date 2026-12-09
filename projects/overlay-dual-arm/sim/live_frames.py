"""Publish all 20 Hz simulation frames in consecutive, independently decodable batches."""
from io import BytesIO
import time

from PIL import Image


PHASES=('reset','observe','approach','pinch','lift','carry','place','withdraw','settle')
WIDTH,HEIGHT,COLUMNS,BATCH=256,160,6,24


class LiveFrames:
    def __init__(self,directory,notify):
        self.directory=directory/'live'
        self.directory.mkdir(exist_ok=True)
        self.notify=notify
        self.index=0
        self.phases=bytearray()
        self.sheet=None

    def add(self,phase,frame):
        if self.sheet is None:
            self.sheet=Image.new('RGB',(WIDTH*COLUMNS,HEIGHT*(BATCH//COLUMNS)))
            self.started=time.monotonic()
        i=len(self.phases)
        self.sheet.paste(frame.resize((WIDTH,HEIGHT),Image.Resampling.BILINEAR),((i%COLUMNS)*WIDTH,(i//COLUMNS)*HEIGHT))
        self.phases.append(PHASES.index(phase) if phase in PHASES else 0)
        if len(self.phases)==BATCH:self.flush()

    def flush(self):
        if not self.phases:return
        # Header: frame count, producer cadence in ms, one phase byte per frame, then JPEG.
        n=len(self.phases)
        ms=round(1000*(time.monotonic()-self.started)/max(1,n-1))
        packet=BytesIO()
        packet.write(bytes((n,min(250,max(50,ms)))))
        packet.write(self.phases)
        self.sheet.save(packet,format='JPEG',quality=72)
        target=self.directory/f'{self.index}.bin'
        tmp=target.with_suffix('.tmp')
        tmp.write_bytes(packet.getvalue());tmp.replace(target)
        self.index+=1
        self.notify(self.index)
        self.phases.clear()
        self.sheet=None
