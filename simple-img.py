import matplotlib

import os

os.environ["QT_API"] = "pyqt5"
matplotlib.use("module://backend_qtqt")

# Now you can use this backend with pyplot
import matplotlib.pyplot as plt


import matplotlib.cbook as cbook
import matplotlib.patches as patches

with cbook.get_sample_data("grace_hopper.jpg") as image_file:
    image = plt.imread(image_file)

fig, ax = plt.subplots()
im = ax.imshow(
    image,
    origin="upper",
    # extent=[1, 10, 1, 10],
)

if True:
    patch = patches.Circle((260, 200), radius=200, transform=ax.transData)
    im.set_clip_path(patch)
else:
    ax.set_xlim(507, 512)
    ax.set_ylim(4, -1)

plt.show()
