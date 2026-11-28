#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include <stdint.h>
#include <string.h>
#include <libdeflate.h>

/* Emit the PNG Sub filter for 16-bit big-endian grayscale samples. */
static PyObject *scanlines(PyObject *self, PyObject *args) {
    Py_buffer view;
    float max_m, a, b;
    PyObject *array;
    if (!PyArg_ParseTuple(args, "Offf", &array, &max_m, &a, &b)) return NULL;
    if (PyObject_GetBuffer(array, &view, PyBUF_FORMAT | PyBUF_C_CONTIGUOUS) < 0) return NULL;
    if (view.ndim != 2 || strcmp(view.format, "f") != 0 || view.shape[1] < 1 ||
        view.shape[0] < 1 || view.shape[0] > PY_SSIZE_T_MAX - view.len / 2) {
        PyBuffer_Release(&view);
        PyErr_SetString(PyExc_ValueError, "expected a contiguous native float32 depth image");
        return NULL;
    }
    const Py_ssize_t h = view.shape[0], w = view.shape[1];
    PyObject *bytes = PyBytes_FromStringAndSize(NULL, h + view.len / 2);
    if (bytes) {
        const float *src = view.buf;
        unsigned char *dst = (unsigned char *)PyBytes_AS_STRING(bytes);
        Py_BEGIN_ALLOW_THREADS
        for (Py_ssize_t y = 0; y < h; ++y) {
            unsigned int last_hi = 0, last_lo = 0;
            *dst++ = 1;
            for (Py_ssize_t x = 0; x < w; ++x) {
                float z = *src++;
                float value = (z > 0 && z < max_m) ? a / z + b : 0;
                uint16_t code = (value >= 1 && value < 65536) ? (uint16_t)value : 0;
                unsigned int hi = code >> 8, lo = code & 255;
                *dst++ = (unsigned char)(hi - last_hi);
                *dst++ = (unsigned char)(lo - last_lo);
                last_hi = hi;
                last_lo = lo;
            }
        }
        Py_END_ALLOW_THREADS
    }
    PyBuffer_Release(&view);
    return bytes;
}

static PyObject *deflate(PyObject *self, PyObject *args) {
    const char *input;
    Py_ssize_t size;
    if (!PyArg_ParseTuple(args, "y#", &input, &size)) return NULL;
    struct libdeflate_compressor *c = libdeflate_alloc_compressor(1);
    if (!c) return PyErr_NoMemory();
    size_t bound = libdeflate_zlib_compress_bound(c, size);
    if (bound > PY_SSIZE_T_MAX) {
        libdeflate_free_compressor(c);
        return PyErr_NoMemory();
    }
    PyObject *out = PyBytes_FromStringAndSize(NULL, (Py_ssize_t)bound);
    if (out) {
        char *dest = PyBytes_AS_STRING(out);
        size_t written;
        Py_BEGIN_ALLOW_THREADS
        written = libdeflate_zlib_compress(c, input, size, dest, bound);
        Py_END_ALLOW_THREADS
        if (!written) {
            Py_CLEAR(out);
            PyErr_SetString(PyExc_RuntimeError, "libdeflate compression failed");
        } else if (_PyBytes_Resize(&out, written) < 0) {
            out = NULL;
        }
    }
    libdeflate_free_compressor(c);
    return out;
}

static PyMethodDef methods[] = {
    {"scanlines", scanlines, METH_VARARGS, "Quantize and apply the lossless PNG Sub filter."},
    {"deflate", deflate, METH_VARARGS, "Compress PNG scanlines with a zlib wrapper."},
    {NULL, NULL, 0, NULL}
};
static struct PyModuleDef module = {PyModuleDef_HEAD_INIT, "_png", NULL, -1, methods};
PyMODINIT_FUNC PyInit__png(void) { return PyModule_Create(&module); }
