#pragma once
// The pinned FFmpeg headers only consult this for legacy pre-UCRT compatibility.
#include <_mingw.h>
#ifndef _UCRT
#error "This build requires the Universal CRT"
#endif
