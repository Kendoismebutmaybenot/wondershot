The bundled stb_image.h and stb_image_write.h are from nothings/stb revision
21866938dc8288aec83f31bb02e655a0d3847cd7 (see LICENSE). The Wonder account portrait
reader compiles only the PNG and JPEG decoders. No file other than a user-selected
image is accepted as an import; files are never decoded by the online transport.
Two lines in stb_image.h have trailing whitespace removed; code is unchanged.
