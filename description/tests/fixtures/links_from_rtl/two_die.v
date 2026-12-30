// SPDX-License-Identifier: Apache-2.0
// SPDX-FileCopyrightText: 2026 IHP GmbH
// The two dies of tests/source_dies.py and a top that joins them, d2d_f0 and
// d2d_f2 exchanged on the way.
`timescale 1ns/1ps
module DRIVER(output d2d_f0, d2d_f1, d2d_f2, input d2d_r0, d2d_r1, CLK, inout VDD, VSS);
  assign d2d_f0 = CLK; assign d2d_f1 = d2d_r0; assign d2d_f2 = d2d_r1;
endmodule

module ECHO(output STATUS, d2d_r0, d2d_r1, input d2d_f0, d2d_f1, d2d_f2, inout VDD, VSS);
  assign STATUS = d2d_f0; assign d2d_r0 = d2d_f1; assign d2d_r1 = d2d_f2;
endmodule

module top;
  wire [4:0] n; wire status; reg clk = 0; supply1 vdd; supply0 vss;
  always #5 clk = ~clk;
  DRIVER u_1(.d2d_f0(n[0]), .d2d_f1(n[1]), .d2d_f2(n[2]), .d2d_r0(n[3]), .d2d_r1(n[4]),
             .CLK(clk), .VDD(vdd), .VSS(vss));
  ECHO u_2(.STATUS(status), .d2d_f0(n[2]), .d2d_f1(n[1]), .d2d_f2(n[0]), .d2d_r0(n[3]),
           .d2d_r1(n[4]), .VDD(vdd), .VSS(vss));
endmodule
