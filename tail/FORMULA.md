# Why two new planes suffice

The claim concerns raw bytes, masks and support counts for one tile of the pinned ordinary reader. Assume stationary sheet geometry, fixed sign, crop and scale, valid finite rays, and a stable readable volume with unchanged empty blocks. Consumers read only the returned views.

## One cursor per claim

Each eligible 256 × 256 tile gets its own cursor. It accepts the centered five- or seven-shift preset in order, with 17 layers per window. Concurrent calls on one cursor, out-of-order requests and reuse after a read failure are rejected. Other tiles have separate state. A single shift and other valid requests that decline the fast path retain the ordinary sampler.

## Placement

For preset length $m$ and zero-based window $j$, the shift and window boundaries are

$$
s_j=2j+1-m,\qquad a=2j,\qquad b=a+17.
$$

Plane $d$ in that window occupies global plane $g=a+d$. Its displacement along the signed normal is $s_j+d-8=s_0+g-8$. Thus the desired window is exactly the half-open interval $[a,b)$.

The first read supplies all 17 planes. Each subsequent window retains 15 and appends planes $b-2,b-1$. A two-plane read centered at $s_j+7.5$ samples half a step on either side, giving precisely $s_j+7,s_j+8$. All these integers and halves are exactly representable. The helper recomputes the ordinary projection from the same sheet for each read. It writes only new bytes, leaving prior windows intact. A complete schedule samples 17 planes for the first depth and two for each later depth. That gives $17+2(m-1)$ planes per ray, or 25 for five windows and 29 for seven.

When all eight interpolation corners lie inside the logical bounds and one block, the local address increments are 1, 64 and 4096 along X, Y and Z. Direct reads therefore supply the same corner bytes, with zero for an empty block. Other samples retain clipped addressing. Interpolation grouping and final rounding stay unchanged.

## When a pixel expires

The first window returns its own mask. For subsequent windows, store one plus the greatest nonzero global plane index at each pixel, or zero if none. Initialization may ignore planes 0 and 1 because neither appears again. The largest stored value is 29.

For each new pair, a nonzero higher byte sets the value to $b$. Otherwise a nonzero lower byte sets it to $b-1$. Two zeros leave it unchanged. By induction this records the latest relevant nonzero byte among the planes seen so far. No future plane has been examined. Support is therefore exactly the strict test $last>a$. Equality means the last nonzero plane was $a-1$, already expired.

Counting true sites gives the new window’s support count. An empty tail can retain support. Only a zero count for the whole window stops the detector’s shift loop. No geometric sites gives a null volume, distinct from allocated all-zero samples.

This argument does not predict physical I/O, timing, cancellation order or downstream floating-point execution traces.
