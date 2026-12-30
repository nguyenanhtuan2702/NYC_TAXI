// Hình thức thanh toán
// paymentorder: thứ tự hiển thị cố định; các nhãn khác, gồm Unknown thật, xếp cuối.
let
    Source = Parquet.Document(File.Contents(RepoFolder & "\data\bi\dimpaymenttype.parquet")),
    WithOrder = Table.AddColumn(
        Source,
        "paymentorder",
        each
            if [paymenttypename] = "Credit card" then 1
            else if [paymenttypename] = "Cash" then 2
            else if [paymenttypename] = "Flex Fare" then 3
            else if [paymenttypename] = "Dispute" then 4
            else if [paymenttypename] = "No charge" then 5
            else 9,
        Int64.Type
    )
in
    WithOrder
