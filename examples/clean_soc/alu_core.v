module alu_core #(
    parameter DATA_W = 16,
    parameter DEPTH  = 8
) (
    input  wire                       clk,
    input  wire                       rst_n,
    input  wire [$clog2(DEPTH)-1:0]   op_sel,
    input  wire [DATA_W-1:0]          op_a,
    input  wire [DATA_W-1:0]          op_b,
    output wire [DATA_W-1:0]          result,
    output wire                       irq_done
);
    assign result   = op_a + op_b;
    assign irq_done = &op_sel;
endmodule
