param(
    [Parameter(Mandatory = $true)]
    [string]$Destination
)

$ErrorActionPreference = "Stop"
$sourceRoot = [IO.Path]::GetFullPath($PSScriptRoot)
$destinationPath = [IO.Path]::GetFullPath($Destination)
$destinationDirectory = Split-Path -Parent $destinationPath
New-Item -ItemType Directory -Path $destinationDirectory -Force | Out-Null
$temporaryPath = Join-Path $destinationDirectory ("." + [guid]::NewGuid().ToString("N") + ".zip.tmp")

Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem
$stream = [IO.File]::Open($temporaryPath, [IO.FileMode]::CreateNew)
$archive = [IO.Compression.ZipArchive]::new($stream, [IO.Compression.ZipArchiveMode]::Create)
try {
    Get-ChildItem -LiteralPath $sourceRoot -File -Recurse -Force | ForEach-Object {
        $relativePath = $_.FullName.Substring($sourceRoot.Length + 1).Replace("\", "/")
        $segments = $relativePath.Split("/")
        $leaf = $segments[-1]
        if ($leaf -eq ".env" -or ($leaf.StartsWith(".env.") -and $leaf -ne ".env.example")) { return }
        if ($segments -contains ".git" -or $segments -contains ".venv" -or
            $segments -contains "__pycache__" -or $segments -contains ".pytest_cache" -or
            $segments -contains ".mypy_cache" -or $segments -contains ".ruff_cache" -or
            $segments -contains "node_modules" -or $segments -contains "dist" -or
            $segments -contains ".vite" -or $segments -contains "coverage" -or
            $segments -contains "data") { return }
        if ($_.FullName -eq $temporaryPath -or $_.Name -like "*.zip.tmp" -or
            $_.Extension -eq ".pyc" -or $_.Extension -eq ".zip" -or
            $_.Name -like "*.tsbuildinfo") { return }

        $entryName = "Campus_OS/$relativePath"
        [IO.Compression.ZipFileExtensions]::CreateEntryFromFile(
            $archive, $_.FullName, $entryName, [IO.Compression.CompressionLevel]::Optimal
        ) | Out-Null
    }
}
finally {
    $archive.Dispose()
}

Move-Item -LiteralPath $temporaryPath -Destination $destinationPath -Force
Write-Output "Created secret-filtered project archive: $destinationPath"
