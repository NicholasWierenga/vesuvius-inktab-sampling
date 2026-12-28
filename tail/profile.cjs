'use strict';

// Synthetic channels in an oblique plane with finite lateral extent.
// The scalar oracle takes Z,Y,X integer coordinates, independently of
// the chunk interface. Constant nonzero chunk padding tests clipping.
const extent = Object.freeze([80,36,67]);

function voxel(z,y,x) {
  if (!Number.isInteger(x) || !Number.isInteger(y) || !Number.isInteger(z))
    throw new TypeError('Expected voxel indices');
  if (x<0 || x>=67 || y<0 || y>=36 || z<0 || z>=80) return 0;
  const distance = Math.abs(y-4-5*(z-60));
  if (x>=54 && x<=60)
    return distance>=47 && distance<=50 ? 192 + (x+13*y+7*z)%61 : 0;
  return distance<=6 ? 71 + (x*x+17*z+11*y+3*y*z)%153 : 0;
}

function make(C,n) {
  if (![1,5,7].includes(n)) throw new RangeError('Unsupported preset');
  const shifts = Object.freeze(Array.from({length:n},(_,i)=>1-n+2*i));
  const grid = f => Float32Array.from({length:143},(_,i)=>f(i%13,Math.floor(i/13)));
  const sheet = new C.Sheet('oblique-channels',
    grid(i=>40.5+2.5*i),grid((i,j)=>4+2.5*j),grid((i,j)=>60+0.5*j),
    13,11,2.5);
  sheet.faceAxis([55.5,32]);
  if (sheet.sign!==-1 || sheet.W!==31 || sheet.H!==26)
    throw new Error('Unexpected projected grid');

  // Prebuild the four immutable-by-contract blocks. No fetch or decoding.
  const bank = new Map();
  for (const z0 of [0,64]) for (const x0 of [0,64]) {
    const block = new Uint8Array(262144).fill(241);
    for (let z=z0;z<Math.min(80,z0+64);z++) for(let y=0;y<36;y++) {
      const start = ((z-z0)*64+y)*64;
      for (let x=x0;x<Math.min(67,x0+64);x++)
        block[start+x-x0]=voxel(z,y,x);
    }
    bank.set((2*z0+x0)/64,block);
  }

  const stats={calls:0,unique:0,bytes:0}, seen=new Set();
  const V={shape:extent,async chunk(z,y,x) {
    if (y!==0 || ![0,1].includes(z) || ![0,1].includes(x))
      throw new RangeError('Block outside generated volume');
    const data=bank.get(2*z+x);
    ++stats.calls;
    if (!seen.has(data)) {
      seen.add(data);
      ++stats.unique;
      stats.bytes+=data.byteLength;
    }
    return data;
  }};

  // Local (13,8) projects to (56.5,14,62) with signed normal near
  // (0,1,-5)/sqrt(26). At t=+/-9 the respective channel walls have positive
  // support, while all |t|<=8 samples miss them. Only shift zero
  // loses this ray. Local (0,8) always includes its nonzero t=0.
  // Local x=23 is at 66.5 (partial), x=24 at 67.5 (outside).
  // For five and seven windows the final two planes have t>=11.
  // Even the nearest corner lies beyond the channel walls, so both
  // planes are zero while the full final window retains support.
  return {sheet,V,voxel,shifts,x0:3,y0:2,S:256,D:17,stats};
}

module.exports={make};
