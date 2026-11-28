"""Snap GPS points onto a route shape: "how many meters into the trip is the bus?"

A shape is the polyline a trip follows (shapes.txt). Each shape point carries
shape_dist_traveled, the meters from the start of the shape; stops carry the
same measure in stop_times.txt. Projecting a vehicle's lat/lon onto the shape
puts the bus and the stops on one number line, so "has the bus reached the
stop?" becomes a comparison of two numbers.

Coordinates: over a single route (tens of km), the Earth is flat enough that
an equirectangular projection around the shape's mean latitude is accurate to
well under a meter; that is far below GPS noise (~10 m), and it lets us use
ordinary 2-D vector math.
"""

import io
import zipfile

import numpy as np
import pandas as pd

EARTH_R = 6_371_000.0  # meters


class Shape:
    def __init__(self, shape_id, lat, lon, dist):
        self.shape_id = shape_id
        lat, lon, dist = (np.asarray(a, dtype=float) for a in (lat, lon, dist))
        if len(lat) < 2:
            raise ValueError("shape %s has fewer than 2 points" % shape_id)
        self.lat0 = float(lat.mean())
        self.lon0 = float(lon.mean())
        self.xy = self.to_xy(lat, lon)          # (n, 2) local meters
        self.dist = dist                         # (n,) meters along the shape
        self.a = self.xy[:-1]                    # segment starts
        self.ab = self.xy[1:] - self.xy[:-1]     # segment vectors
        self.ab_len2 = (self.ab ** 2).sum(axis=1)

    @property
    def length(self):
        return float(self.dist[-1])

    def to_xy(self, lat, lon):
        """Lat/lon (degrees) -> local x/y meters around this shape's center."""
        lat, lon = np.asarray(lat, dtype=float), np.asarray(lon, dtype=float)
        x = np.radians(lon - self.lon0) * EARTH_R * np.cos(np.radians(self.lat0))
        y = np.radians(lat - self.lat0) * EARTH_R
        return np.stack([x, y], axis=-1)

    def project(self, lat, lon, min_dist=None, max_dist=None):
        """Snap one point to the shape.

        Returns (dist_along_m, offset_m): how far along the shape the closest
        point is, and how far the GPS point is from the shape (sideways error).

        min_dist / max_dist restrict the search to part of the shape. Needed
        where a shape passes the same street twice (loops, out-and-back
        segments): there the closest point can be on the wrong pass, and only
        knowing roughly where the bus was a moment ago picks the right one.
        """
        p = self.to_xy(lat, lon)
        ap = p - self.a
        # t = how far along each segment the perpendicular foot falls, clamped to the segment.
        with np.errstate(invalid="ignore", divide="ignore"):
            t = np.where(self.ab_len2 > 0, (ap * self.ab).sum(axis=1) / self.ab_len2, 0.0)
        # Allowed range of t on each segment: all of it, unless the
        # [min_dist, max_dist] window cuts the segment partway.
        d0, d1 = self.dist[:-1], self.dist[1:]
        seg = d1 - d0
        lo, hi = np.zeros(len(t)), np.ones(len(t))
        with np.errstate(invalid="ignore", divide="ignore"):
            if min_dist is not None:
                lo = np.where(seg > 0, (min_dist - d0) / seg, np.where(d0 >= min_dist, 0.0, np.inf))
            if max_dist is not None:
                hi = np.where(seg > 0, (max_dist - d0) / seg, np.where(d0 <= max_dist, 1.0, -np.inf))
        lo, hi = np.clip(lo, 0.0, np.inf), np.clip(hi, -np.inf, 1.0)
        ok = lo <= hi                            # some of this segment lies in the window
        if not ok.any():
            raise ValueError("no part of shape %s lies in [%s, %s]" % (self.shape_id, min_dist, max_dist))
        t = np.clip(t, np.where(ok, lo, 0.0), np.where(ok, hi, 1.0))
        foot = self.a + t[:, None] * self.ab
        offset = np.sqrt(((p - foot) ** 2).sum(axis=1))
        along = d0 + t * seg
        offset = np.where(ok, offset, np.inf)
        i = int(np.argmin(offset))
        return float(along[i]), float(offset[i])


def load_shapes(gtfs_zip):
    """{shape_id: Shape} from a static GTFS zip (needs shape_dist_traveled)."""
    with zipfile.ZipFile(gtfs_zip) as z:
        df = pd.read_csv(io.BytesIO(z.read("shapes.txt")),
                         dtype={"shape_id": str}, encoding="utf-8-sig")
    if "shape_dist_traveled" not in df or df.shape_dist_traveled.isna().any():
        raise ValueError("shapes.txt lacks shape_dist_traveled; compute it before snapping")
    df = df.sort_values(["shape_id", "shape_pt_sequence"])
    return {sid: Shape(sid, g.shape_pt_lat.values, g.shape_pt_lon.values, g.shape_dist_traveled.values)
            for sid, g in df.groupby("shape_id", sort=False)}
