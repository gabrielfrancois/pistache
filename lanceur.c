/* Pistache.app : fait tourner Python dans ce processus même. Pour macOS il n'y a donc qu'une seule
   application, avec son nom, son icône et ses autorisations. La quitter arrête vraiment tout. */
#include <Python.h>
#include <dlfcn.h>
#include <libgen.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#ifdef __APPLE__
#include <mach-o/dyld.h>
#define LIB "libpython3.12.dylib"
#else
#define LIB "libpython3.12.so.1.0"
#endif

static void *lib;
static void *f(const char *nom) {
    void *p = dlsym(lib, nom);
    if (!p) { fprintf(stderr, "Pistache : %s introuvable\n", nom); exit(1); }
    return p;
}

int main(int argc, char **argv) {
    char brut[PATH_MAX], moi[PATH_MAX], maison[PATH_MAX], chemin[PATH_MAX];
#ifdef __APPLE__
    uint32_t n = sizeof brut;
    if (_NSGetExecutablePath(brut, &n) != 0) return 1;
#else
    ssize_t n = readlink("/proc/self/exe", brut, sizeof brut - 1);
    if (n < 0) return 1;
    brut[n] = 0;
#endif
    if (!realpath(brut, moi)) return 1;
    char *contenu = dirname(dirname(moi));              /* …/Pistache.app/Contents */
    if (snprintf(maison, sizeof maison, "%s/Resources/python", contenu) >= (int)sizeof maison) return 1;
    snprintf(chemin, sizeof chemin, "%s/lib/" LIB, maison);
    lib = dlopen(chemin, RTLD_NOW | RTLD_GLOBAL);
    if (!lib) { fprintf(stderr, "Pistache : %s\n", dlerror()); return 1; }

    void (*init)(PyConfig *) = f("PyConfig_InitPythonConfig");
    PyStatus (*texte)(PyConfig *, wchar_t **, const char *) = f("PyConfig_SetBytesString");
    PyStatus (*demarre)(const PyConfig *) = f("Py_InitializeFromConfig");
    int (*lance)(void) = f("Py_RunMain");
    int (*erreur)(PyStatus) = f("PyStatus_Exception");
    void (*sors)(PyStatus) = f("Py_ExitStatusException");

    PyConfig c;
    init(&c);
    c.use_environment = 0;        /* ignore les réglages Python de l'utilisateur */
    c.user_site_directory = 0;
    c.write_bytecode = 0;         /* n'écrit jamais dans l'application signée */
    c.parse_argv = 0;
    c.install_signal_handlers = 0;
    PyStatus s = texte(&c, &c.home, maison);
    if (erreur(s)) sors(s);
    snprintf(chemin, sizeof chemin, "%s/bin/python3", maison);
    s = texte(&c, &c.program_name, chemin);
    if (erreur(s)) sors(s);
    snprintf(chemin, sizeof chemin, "%s/Resources/demarre.py", contenu);
    s = texte(&c, &c.run_filename, chemin);
    if (erreur(s)) sors(s);
    s = demarre(&c);
    if (erreur(s)) sors(s);
    (void)argc; (void)argv;
    return lance();
}
