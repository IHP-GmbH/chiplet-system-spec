`timescale 1ns/1ps
module top; wire [4:0] n; wire status; reg clk = 0; supply1 vdd; supply0 vss;
  always #5 clk = ~clk;
`include "pairing.vh"
endmodule
