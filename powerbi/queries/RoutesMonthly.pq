// Mart: tháng × khu vực đón × khu vực trả (A7, B5)
let
    Source = Parquet.Document(File.Contents(RepoFolder & "\data\bi\mart_routes_monthly.parquet")),
    WithMonthKey = Table.AddColumn(Source, "monthkey", each [year] * 100 + [month], Int64.Type),
    WithRouteKey = Table.AddColumn(WithMonthKey, "route_key",
        each Text.From([pickup_locationid]) & " → " & Text.From([dropoff_locationid]), type text),
    WithRouteDisplay = Table.AddColumn(WithRouteKey, "route_display",
        each [pickup_zone] & " (" & Text.From([pickup_locationid]) & ") → "
            & [dropoff_zone] & " (" & Text.From([dropoff_locationid]) & ")", type text)
in
    WithRouteDisplay
