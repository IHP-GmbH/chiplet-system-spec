module DRIVER(output d2d_f0, d2d_f1, d2d_f2, input d2d_r0, d2d_r1, CLK, inout VDD, VSS);
  assign d2d_f0 = CLK; assign d2d_f1 = d2d_r0 & CLK; assign d2d_f2 = d2d_r1;
endmodule
