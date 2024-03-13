import time
import matplotlib
import os
# os.environ['QT_API'] = 'PySide2'
# os.environ['QT_API'] = 'pyqt6'

import backend_qt5qt5 as _

import numpy as np


matplotlib.use('qtagg')
# Now you can use this backend with pyplot
import matplotlib.pyplot as plt

import numpy as np
import matplotlib.pyplot as plt
import matplotlib.animation as animation
import matplotlib.text

fig, ax = plt.subplots()

x = np.linspace(0, 2*np.pi, 100_000)
line, = ax.plot(x, np.sin(x))

import collections
call_times = collections.deque()

text = matplotlib.text.Text(
    0.5, 0.01, '', transform=ax.transAxes,
)
ax.add_artist(text)

line2, = ax.plot(x + 1, np.cos(x) - 0.5, color='red')


plt.title('Foo $E=mc^2$', fontsize=15, weight="bold")
def animate(i):
    now = time.monotonic()
    call_times.append(time.monotonic())
    sample_length = 3
    while (now - call_times[0]) > sample_length:
        call_times.popleft()
    n = len(call_times)
    # print('FPS: ', n / sample_length, f'({n} samples)')
    text.set_text(f'FPS: {n/sample_length:.1f} ({n} samples)')

    line.set_ydata(np.sin(x + i/10.0))  # update the data
    return line, text


# Init only required for blitting to give a clean slate.
def init():
    line.set_ydata(np.ma.array(x, mask=True))
    return line,

ani = animation.FuncAnimation(fig, animate, np.arange(1, 360), init_func=init,
                              interval=1, blit=True)
plt.show()