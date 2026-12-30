module ECHO(output STATUS, d2d_r0, d2d_r1, input d2d_f0, d2d_f1, d2d_f2, inout VDD, VSS);
  assign STATUS = d2d_f0; assign d2d_r0 = d2d_f1; assign #3 d2d_r1 = d2d_f2;
endmodule
