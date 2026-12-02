param(
    [Parameter(Mandatory=$true)][string]$Source,
    [Parameter(Mandatory=$true)][string]$Output,
    [Parameter(Mandatory=$true)][string]$PageList,
    [string]$TitleFile,
    [string]$TextInfo,
    [string]$TextColors,
    [string]$PanelInfo,
    [string]$TextMoves,
    [switch]$DetextBody
)
$ErrorActionPreference = 'Stop'
$copy = Join-Path $Output 'source-copy.pptx'
$titles = if ($TitleFile) { Get-Content -LiteralPath $TitleFile -Raw -Encoding UTF8 | ConvertFrom-Json }
$colors = if ($TextColors) { Get-Content -LiteralPath $TextColors -Raw -Encoding UTF8 | ConvertFrom-Json }
$moves = if ($TextMoves) { Get-Content -LiteralPath $TextMoves -Raw -Encoding UTF8 | ConvertFrom-Json }
function Get-TextShapes($Shapes, [string]$Prefix = '') {
    foreach ($shape in $Shapes) {
        $key = "$Prefix$($shape.Id)"
        if ($shape.Type -eq 6) {
            Get-TextShapes $shape.GroupItems "$key/"
        } elseif ($shape.HasTextFrame -eq -1 -and $shape.TextFrame.HasText -eq -1) {
            [pscustomobject]@{ Key = $key; Shape = $shape; Range = $shape.TextFrame.TextRange }
        }
    }
}
Copy-Item -LiteralPath $Source -Destination $copy
$application = New-Object -ComObject PowerPoint.Application
try {
    $presentation = $application.Presentations.Open($copy, -1, 0, 0)
    try {
        foreach ($number in ($PageList -split ',')) {
            $slide = $presentation.Slides.Item([int]$number)
            if ($titles) {
                $title = $titles.$number
                if ($title) {
                    $matches = @(
                        foreach ($shape in $slide.Shapes) {
                            if ($shape.HasTextFrame -eq -1 -and $shape.TextFrame.HasText -eq -1 -and
                                ($shape.TextFrame.TextRange.Text.Trim() -eq $title)) { $shape }
                        }
                    )
                    if ($matches.Count -ne 1) { throw "PPT slide ${number}: separate the title into one text box before reuse." }
                    $matches[0].Delete()
                }
            }
            if ($TextInfo) {
                $width = $presentation.PageSetup.SlideWidth
                $height = $presentation.PageSetup.SlideHeight
                $runs = @(
                    foreach ($shape in Get-TextShapes $slide.Shapes) {
                        $range = $shape.Range
                        for ($index = 1; $index -le $range.Runs().Count; $index++) {
                            $part = $range.Runs($index, 1)
                            if ($part.Text.Trim() -and $part.BoundWidth -gt 0 -and $part.BoundHeight -gt 0) {
                                [pscustomobject]@{
                                    key = $shape.Key; start = $part.Start - $range.Start + 1
                                    length = $part.Length; rgb = $part.Font.Color.RGB
                                    box = @(($part.BoundLeft * 1920 / $width), ($part.BoundTop * 1080 / $height),
                                            ($part.BoundWidth * 1920 / $width), ($part.BoundHeight * 1080 / $height))
                                }
                            }
                        }
                    }
                )
                ConvertTo-Json -InputObject $runs -Depth 4 -Compress | Set-Content -LiteralPath $TextInfo -Encoding UTF8
                if ($PanelInfo) {
                    function Get-PanelShapes($Shapes, [string]$Prefix = '') {
                        foreach ($shape in $Shapes) {
                            $key = "$Prefix$($shape.Id)"
                            if ($shape.Type -eq 6) {
                                Get-PanelShapes $shape.GroupItems "$key/"
                                continue
                            }
                            $isText = $shape.HasTextFrame -eq -1 -and $shape.TextFrame.HasText -eq -1
                            $fillRgb = $null
                            try {
                                if ($shape.Fill.Visible -eq -1) { $fillRgb = [int]$shape.Fill.ForeColor.RGB }
                            } catch { $fillRgb = $null }
                            if (!$isText -and ($shape.Type -ne 1 -or $null -eq $fillRgb)) { continue }
                            $text = if ($isText) { $shape.TextFrame.TextRange.Text } else { '' }
                            $row = [ordered]@{
                                key = [string]$key
                                text = $text
                                box = @(($shape.Left * 1920 / $width), ($shape.Top * 1080 / $height),
                                        ($shape.Width * 1920 / $width), ($shape.Height * 1080 / $height))
                            }
                            if ($null -ne $fillRgb) { $row.fill_rgb = $fillRgb }
                            if ($isText) {
                                $frame = $shape.TextFrame
                                $fontSize = 0
                                try {
                                    # Font.Size is points on the slide; map into the same 1920 canvas as box.
                                    $fontSize = [double]$frame.TextRange.Font.Size * 1920.0 / $width
                                } catch { $fontSize = 0 }
                                $row.font_size = $fontSize
                                $row.margins = @(
                                    ($frame.MarginLeft * 1920 / $width),
                                    ($frame.MarginTop * 1080 / $height),
                                    ($frame.MarginRight * 1920 / $width),
                                    ($frame.MarginBottom * 1080 / $height)
                                )
                                $hasBullet = $false
                                $paragraphs = @()
                                try {
                                    $paras = $frame.TextRange.Paragraphs()
                                    for ($pi = 1; $pi -le $paras.Count; $pi++) {
                                        $para = $paras.Item($pi)
                                        $bulletType = 0
                                        try { $bulletType = [int]$para.ParagraphFormat.Bullet.Type } catch { $bulletType = 0 }
                                        # ppBulletNone = 0; any other type means a real list mark
                                        $isBullet = $bulletType -ne 0
                                        if ($isBullet) { $hasBullet = $true }
                                        $paragraphs += [pscustomobject]@{
                                            text = $para.Text
                                            bullet = $isBullet
                                            bullet_type = $bulletType
                                        }
                                    }
                                } catch { }
                                $row.bullet = $hasBullet
                                if ($paragraphs.Count -gt 0) { $row.paragraphs = $paragraphs }
                            }
                            [pscustomobject]$row
                        }
                    }
                    $objects = @(Get-PanelShapes $slide.Shapes)
                    ConvertTo-Json -InputObject $objects -Depth 4 -Compress | Set-Content -LiteralPath $PanelInfo -Encoding UTF8
                }
                if (-not $DetextBody) { continue }
            }
            if ($colors) {
                foreach ($shape in Get-TextShapes $slide.Shapes) {
                    foreach ($change in $colors) {
                        if ($change.key -eq $shape.Key) {
                            $part = $shape.Range.Characters([int]$change.start, [int]$change.length)
                            $part.Font.Color.RGB = [int]$change.rgb
                        }
                    }
                }
            }
            if ($moves) {
                foreach ($item in Get-TextShapes $slide.Shapes) {
                    foreach ($move in $moves) {
                        if ($move.key -eq $item.Key) {
                            $item.Shape.Left += $move.dx * $presentation.PageSetup.SlideWidth / 1920
                            $item.Shape.Top += $move.dy * $presentation.PageSetup.SlideHeight / 1080
                        }
                    }
                }
            }
            if ($DetextBody) {
                # Clear glyphs but keep filled shapes / pictures so the raster underlay
                # looks like the PPT without stacking the same words under editable nodes.
                foreach ($item in @(Get-TextShapes $slide.Shapes)) {
                    try { $item.Range.Text = '' } catch { }
                }
            }
            $slide.FollowMasterBackground = 0
            $fill = $slide.Background.Fill
            $fill.Solid()
            $fill.ForeColor.RGB = 0
            $slide.Export((Join-Path $Output "dark-$number.png"), 'PNG', 1920, 1080)
            $fill.ForeColor.RGB = 16777215
            $slide.Export((Join-Path $Output "light-$number.png"), 'PNG', 1920, 1080)
        }
    } finally {
        $presentation.Saved = -1
        $presentation.Close()
    }
} finally {
    [void][Runtime.InteropServices.Marshal]::ReleaseComObject($application)
    Remove-Item -LiteralPath $copy -ErrorAction SilentlyContinue
}