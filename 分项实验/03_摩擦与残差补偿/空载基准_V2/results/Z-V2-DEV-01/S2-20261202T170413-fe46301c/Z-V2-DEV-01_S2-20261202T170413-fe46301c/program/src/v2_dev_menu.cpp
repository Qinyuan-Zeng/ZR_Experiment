#include <windows.h>
#include <process.h>
#include <filesystem>
#include <iostream>
#include <cstdlib>
#include <string>

int closeoutMain(int argc, char** argv, bool)
{
    namespace fs = std::filesystem;
    wchar_t module[32768]{};
    const auto n = GetModuleFileNameW(nullptr, module, 32768);
    if (!n || n == 32768) return 1;
    auto root = fs::path(module).parent_path();
    while (root != root.root_path() && !fs::exists(root / "ZRFrictionCurrent.vcxproj"))
        root = root.parent_path();
    wchar_t profile[32768]{};
    const auto count = GetEnvironmentVariableW(L"USERPROFILE", profile, 32768);
    if (!count || count >= 32768) return 1;
    const auto python = fs::path(profile) / L".cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe";
    const auto script = root / fs::u8path(u8"空载基准_V2/dev_capture.py");
    const bool preview = argc == 2 && std::string(argv[1]) == "--preview";
    if (argc != 1 && !preview) return 1;
    const auto quotedScript = L"\"" + script.wstring() + L"\"";
    const wchar_t* args[] = {L"python", L"-X", L"utf8", quotedScript.c_str(), preview ? L"--preview" : nullptr, nullptr};
    const auto rc = _wspawnv(_P_WAIT, python.c_str(), args);
    if (rc != 0 && !preview) {
        std::cerr << "V2 development acquisition stopped. See the message above. Press Enter to close.\n";
        std::cin.get();
    }
    return rc == 0 ? 0 : 1;
}


