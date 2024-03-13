This is a backend which uses the Qt primitives to render a matplotlib figure.
There is no Agg rendering here - this enables us to make use of the GPU and to optimise
the drawing pipeline.



Matplotlib TODOs:

 * Backends should be separated from renderers - the code is very messy, and this is because the base renderer implementation is not standard enough. It should be possible for a generic backend implementation (e.g. Qt, Wx, etc.) to take any (rasterising) renderer.

 * remove BufferRegion from the agg backend - it is not necessary, and means that other backends have to do a lot of work to make copy_from_bbox and restore_region to work properly. Instead, the backend should remember the bbox that was requested. This means that the backend can no longer change the bbox that it represents, but that functionality isn't used, and is questionable anyway, given the request is for a specific bbox in the first place.
 The big concern may be that we now need to track the bbox as well as the result of the call - there are a few widgets which may need  to be refined in this regard.
 It would be great to standardise the methods - perhaps with a mixin. Currently, there are no rules about what the return type represents, and IMO there should be (currently that means that technically a non-raster backend could implement blitting. There is no use for such functionality IMO).
  Also https://github.com/matplotlib/matplotlib/blob/3c118619c7fe98326cfa7d7a94526ce2a0b1a62c/src/_backend_agg_wrapper.cpp#L47.

 * It should be possible for the backend to optimise the drawing. For example, the image clipping currently happens in the image artist - it could be the case that the image clipping could be done more efficiently by the backend. The backend should ask renderer if it has an efficient way of rendering a specific artist, and only if not, fall back to optimisations that exist on the artist. I envisage something like the AST dispatch mechanism.

 * The object being passed to the renderer should be unique, and if unchanged, should be the same. For example, and image being passed should not have changed id if the image is unchanged. If the image has been changed, then a new array should be passed (it can still point to the same memory). Otherwise, we should find a way to inform the renderer whether an object has changed (less appealing). This should apply for images, paths, and ...

  