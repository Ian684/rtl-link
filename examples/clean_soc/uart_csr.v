module uart_csr #(
    parameter ADDR_W = 12
) (
    input  wire              clk,
    input  wire              rst_n,
    input  wire [ADDR_W-1:0] addr,
    input  wire [31:0]       wdata,
    output wire [31:0]       rdata,
    output wire              tx_irq
);
    assign rdata  = {20'h0, addr};
    assign tx_irq = wdata[0];
endmodule
