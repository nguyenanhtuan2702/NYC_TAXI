// Bảng tĩnh cho slicer Map mode (trang Routes & Map);
// measure Zone Map Value đọc MapMode[mode].
// Không tạo quan hệ với bảng nào.
let
    Source = #table(
        type table [mode = text],
        {
            {"Pickup"},
            {"Dropoff"}
        }
    )
in
    Source
