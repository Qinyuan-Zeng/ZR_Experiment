#include <windows.h>

#include <filesystem>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

namespace {
namespace fs = std::filesystem;

fs::path menuScript()
{
    std::vector<wchar_t> module(32768);
    const DWORD length = GetModuleFileNameW(nullptr, module.data(), static_cast<DWORD>(module.size()));
    if (length == 0 || length >= module.size()) {
        throw std::runtime_error("Could not locate the launcher.");
    }
    for (auto dir = fs::path(std::wstring(module.data(), length)).parent_path(); !dir.empty();) {
        if (fs::is_regular_file(dir / "ZRFrictionCurrent.vcxproj")) {
            return dir / L"\u6536\u5c3e\u4e0eE" / "turn_menu.py";
        }
        const auto parent = dir.parent_path();
        if (parent == dir) break;
        dir = parent;
    }
    throw std::runtime_error("Could not locate the Stage 3 project.");
}

fs::path pythonRuntime()
{
    const DWORD required = GetEnvironmentVariableW(L"USERPROFILE", nullptr, 0);
    if (!required) throw std::runtime_error("USERPROFILE is unavailable.");
    std::vector<wchar_t> value(required);
    const DWORD written = GetEnvironmentVariableW(L"USERPROFILE", value.data(), required);
    if (!written || written >= required) throw std::runtime_error("Could not read USERPROFILE.");
    return fs::path(value.data()) / ".cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe";
}
}

int main()
{
    try {
        const auto python = pythonRuntime();
        const auto script = menuScript();
        if (!fs::is_regular_file(python) || !fs::is_regular_file(script)) {
            throw std::runtime_error("The bundled Python runtime or the Stage 3 menu is missing.");
        }
        auto command = L"\"" + python.wstring() + L"\" -X utf8 -B \"" + script.wstring() + L"\"";
        STARTUPINFOW startup{};
        startup.cb = sizeof(startup);
        PROCESS_INFORMATION process{};
        if (!CreateProcessW(python.c_str(), command.data(), nullptr, nullptr, FALSE, 0, nullptr,
                            script.parent_path().c_str(), &startup, &process)) {
            throw std::runtime_error("The operator menu could not be started.");
        }
        CloseHandle(process.hThread);
        const auto waited = WaitForSingleObject(process.hProcess, INFINITE);
        DWORD result = 1;
        if (waited == WAIT_OBJECT_0) GetExitCodeProcess(process.hProcess, &result);
        CloseHandle(process.hProcess);
        if (!result) return 0;
        std::cerr << "The operator menu exited with status " << result << ".\n";
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
    }
    std::cerr << "Press Enter to close.\n";
    std::cin.get();
    return 1;
}
