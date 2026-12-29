  DRIVER u_1(.d2d_f0(n[0]), .d2d_f1(n[1]), .d2d_f2(n[2]), .d2d_r0(n[3]), .d2d_r1(n[4]),
             .CLK(clk), .VDD(vdd), .VSS(vss));
  ECHO u_2(.STATUS(status), .d2d_f0(n[0]), .d2d_f1(n[1]), .d2d_f2(n[2]), .d2d_r0(n[3]),
           .d2d_r1(n[4]), .VDD(vdd), .VSS(vss));
