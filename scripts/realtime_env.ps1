function Resolve-FullPath {
    param(
        [string]$BasePath,
        [string]$InputPath
    )

    if ([string]::IsNullOrWhiteSpace($InputPath)) {
        return ""
    }

    if ([System.IO.Path]::IsPathRooted($InputPath)) {
        return [System.IO.Path]::GetFullPath($InputPath)
    }

    return [System.IO.Path]::GetFullPath((Join-Path $BasePath $InputPath))
}

function Import-RealtimeEnvFile {
    param(
        [string]$BasePath,
        [string]$EnvFile
    )

    if ([string]::IsNullOrWhiteSpace($EnvFile)) {
        return
    }

    $resolvedEnvFile = Resolve-FullPath -BasePath $BasePath -InputPath $EnvFile
    if (-not (Test-Path -LiteralPath $resolvedEnvFile)) {
        throw "Env file not found: $resolvedEnvFile"
    }

    Get-Content -LiteralPath $resolvedEnvFile | ForEach-Object {
        $line = $_.Trim()
        if (-not $line -or $line.StartsWith("#")) {
            return
        }

        $delimiterIndex = $line.IndexOf("=")
        if ($delimiterIndex -lt 1) {
            return
        }

        $name = $line.Substring(0, $delimiterIndex).Trim()
        $value = $line.Substring($delimiterIndex + 1).Trim()

        if (
            ($value.StartsWith('"') -and $value.EndsWith('"')) -or
            ($value.StartsWith("'") -and $value.EndsWith("'"))
        ) {
            $value = $value.Substring(1, $value.Length - 2)
        }

        Set-Item -Path "Env:$name" -Value $value
    }
}

function Set-ScopedEnvValue {
    param(
        [string]$Name,
        [bool]$IsBound,
        [string]$Value,
        [string]$DefaultValue = "",
        [switch]$ResolveAsPath,
        [string]$BasePath = ""
    )

    if ($IsBound) {
        if ([string]::IsNullOrWhiteSpace($Value)) {
            Remove-Item -Path "Env:$Name" -ErrorAction SilentlyContinue
            return
        }

        $finalValue = $Value
        if ($ResolveAsPath) {
            $finalValue = Resolve-FullPath -BasePath $BasePath -InputPath $Value
        }
        Set-Item -Path "Env:$Name" -Value $finalValue
        return
    }

    if (-not (Get-Item -Path "Env:$Name" -ErrorAction SilentlyContinue)) {
        if (-not [string]::IsNullOrWhiteSpace($DefaultValue)) {
            $finalValue = $DefaultValue
            if ($ResolveAsPath) {
                $finalValue = Resolve-FullPath -BasePath $BasePath -InputPath $DefaultValue
            }
            Set-Item -Path "Env:$Name" -Value $finalValue
        }
    }
}

function Resolve-RealtimePython {
    param(
        [string]$RepoRoot,
        [string]$PythonExe,
        [string]$VenvDir = ".venv_realtime"
    )

    if (-not [string]::IsNullOrWhiteSpace($PythonExe)) {
        return Resolve-FullPath -BasePath $RepoRoot -InputPath $PythonExe
    }

    $venvPython = Join-Path (Resolve-FullPath -BasePath $RepoRoot -InputPath $VenvDir) "Scripts\python.exe"
    if (Test-Path -LiteralPath $venvPython) {
        return $venvPython
    }

    return "python"
}
