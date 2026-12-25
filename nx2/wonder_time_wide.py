# Ultrawide: camera areas keep the stock 16:9 width, and a camera limit narrower than the wide view is centred
# (host/wonder_time_wide.c). The course-clear photo takes the 16:9 framing of a wider or taller picture. At 16:9 every handler leaves the game's own values.
SITES = (
    (0x805E21B8, 0xBD409900, "hos_wt_stock_width(c, 0);"),  # OA camera area loader: a 27.5-wide area
    (0x816761DC, 0xBD409964, "hos_wt_stock_width(c, 4);"),  # OB actor camera area: a 27.5-wide key
    (0x80858E98, 0xBD409906, "hos_wt_stock_width(c, 6);"),  # screen frame: minimum width of an area
    (0x80859540, 0xBD409921, "hos_wt_stock_width(c, 1);"),  # "the course is exactly one screen"
    (0x8043DC78, 0xBD49A680, "hos_wt_centre_limits(c);"),  # camera: left/right scroll limits, before the clamp
    (0x806A566C, 0xBD0126A1, "hos_wt_photo_area(c);"),  # course-clear photo: its frame buffer is set up
    (0x8010B248, 0x2D450D02, "hos_wt_plate_layout(c);"),  # frosted plate, Window mode: where it samples
)
