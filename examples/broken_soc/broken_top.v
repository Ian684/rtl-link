module broken_top (
    input  wire        clk,
    input  wire        rst_n,
    input  wire [15:0] narrow_bus,
    input  wire [11:0] addr,
    output wire [31:0] rdata,
    output wire        shared_irq
);
    wire [31:0] full_bus;

    // 1. Parameterized width mismatch (32b vs 16b), unknown port, missing rst_n, const to output
    alu_core #(
        .DATA_W(32),
        .DEPTH(16)
    ) u_alu (
        .clk(clk),
        .op_sel(4'h3),
        .op_a(narrow_bus),
        .op_b(32'h0),
        .result(32'h0),
        .irq_done(shared_irq),
        .bogus_pin(clk)
    );

    // 2. Multi-driver on shared_irq
    uart_csr #(
        .ADDR_W(12)
    ) u_uart (
        .clk(clk),
        .rst_n(rst_n),
        .addr(addr),
        .wdata(full_bus),
        .rdata(rdata),
        .tx_irq(shared_irq)
    );

    // 3. Unknown module
    pll_ip u_pll (
        .refclk(clk)
    );
endmodule
