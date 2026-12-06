module soc_top (
    input  wire        clk,
    input  wire        rst_n,
    input  wire [3:0]  alu_op,
    input  wire [31:0] bus_wdata,
    input  wire [7:0]  uart_page,
    output wire [31:0] alu_out,
    output wire [31:0] csr_rdata,
    output wire        irq_any
);
    wire       alu_irq;
    wire       uart_irq;

    alu_core #(
        .DATA_W(32),
        .DEPTH(16)
    ) u_alu (
        .clk(clk),
        .rst_n(rst_n),
        .op_sel(alu_op),
        .op_a(bus_wdata),
        .op_b(32'h0000_0001),
        .result(alu_out),
        .irq_done(alu_irq)
    );

    uart_csr #(
        .ADDR_W(12)
    ) u_uart (
        .clk(clk),
        .rst_n(rst_n),
        .addr({4'h0, uart_page}),
        .wdata(bus_wdata),
        .rdata(csr_rdata),
        .tx_irq(uart_irq)
    );

    assign irq_any = alu_irq | uart_irq;
endmodule
